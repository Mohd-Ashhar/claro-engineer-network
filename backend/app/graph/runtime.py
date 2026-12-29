"""What every workflow step shares: logging, model calls and error handling."""

import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from decimal import Decimal
from functools import partial
from typing import Any, Literal
from uuid import UUID

from langgraph.errors import GraphInterrupt
from pydantic import BaseModel
from sqlalchemy import update

from app.config import get_settings
from app.db import transaction
from app.llm.base import Effort, LLMError, LLMProvider, LLMResult, Task, Tool, ToolAnswer, Turn, load_prompt
from app.models import ResearchRun
from app.services import costs, execution_log
from app.services.redaction import RedactedDocument
from app.sources.fetcher import Fetcher
from app.sources.search import SearchProvider

Agent = Literal["scout", "analyst", "campaign", "system"]
ToolHandler = Callable[[Any], Awaitable[ToolAnswer]]


class RunError(Exception):
    """Stops the run. The message is shown to the operator."""


@dataclass(frozen=True)
class Dependencies:
    llm: LLMProvider
    search: SearchProvider
    fetcher: Fetcher


@dataclass
class ToolCall:
    """How a tool call went. Written to the execution log when it ends."""

    outcome: execution_log.Outcome = "succeeded"
    summary: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    search_cost: Decimal | None = None


@dataclass
class Step:
    """One execution of one workflow step."""

    deps: Dependencies
    run_id: UUID
    agent: Agent
    node: str
    # Shown in the execution log when the step finishes.
    summary: dict[str, Any] = field(default_factory=dict)

    @asynccontextmanager
    async def tool(self, name: str, about: dict[str, Any]) -> AsyncIterator[ToolCall]:
        """Log one call to something other than the model."""
        async with transaction() as session:
            log_id = await execution_log.start(
                session, self.run_id, agent=self.agent, node=self.node, tool=name, summary=about
            )
        started, call = time.perf_counter(), ToolCall()
        try:
            yield call
        except Exception as exc:
            call.outcome, call.error = "failed", call.error or f"Unexpected error: {type(exc).__name__}"
            raise
        finally:
            async with transaction() as session:
                await execution_log.finish(
                    session,
                    log_id,
                    call.outcome,
                    duration_ms=_elapsed(started),
                    summary=call.summary,
                    error=call.error,
                    cost=call.search_cost or Decimal(0),
                    cost_category="none" if call.search_cost is None else "search",
                )

    async def ask_model[T: BaseModel](
        self,
        *,
        task: Task,
        prompt_name: str,
        prompt: str,
        schema: type[T],
        documents: Sequence[RedactedDocument] = (),
        effort: Effort = "low",
        about: dict[str, Any] | None = None,
    ) -> T:
        """One question, one reply that fits the schema."""
        result = await self._call_model(
            about,
            lambda: self.deps.llm.structured(
                task=task,
                system=load_prompt(prompt_name),
                prompt=prompt,
                schema=schema,
                documents=documents,
                effort=effort,
            ),
        )
        return result.data

    async def ask_model_with_tools[T: BaseModel](
        self,
        *,
        task: Task,
        prompt_name: str,
        prompt: str,
        schema: type[T],
        tools: Sequence[tuple[Tool, ToolHandler]],
        most_calls: int,
        documents: Sequence[RedactedDocument] = (),
        effort: Effort = "low",
        about: dict[str, Any] | None = None,
    ) -> T:
        """Let the model ask for tools, up to a limit. After that it has to answer with what it has."""
        handlers = {tool.name: handler for tool, handler in tools}
        conversation = self.deps.llm.converse(
            task=task,
            system=load_prompt(prompt_name),
            prompt=prompt,
            schema=schema,
            tools=[tool for tool, _ in tools],
            documents=documents,
            effort=effort,
        )
        used = 0
        while True:
            allowed = used < most_calls
            turn = await self._call_model(about, partial(conversation.reply, tools_allowed=allowed))
            if turn.data is not None:
                return turn.data
            if not allowed or not turn.requests:
                raise LLMError("no_output", "The model returned no usable reply.")
            answers = []
            for request in turn.requests:
                if used >= most_calls:
                    answer = ToolAnswer("No calls are left. Answer with what you have.", failed=True)
                elif request.arguments is None:
                    answer = ToolAnswer("This call does not fit the tool.", failed=True)
                else:
                    answer = await handlers[request.name](request.arguments)
                used += 1
                answers.append((request, answer))
            conversation.answer(answers)

    async def _call_model[R: LLMResult[Any] | Turn[Any]](
        self, about: dict[str, Any] | None, call: Callable[[], Awaitable[R]]
    ) -> R:
        """Log the call and record its cost. An unusable reply gets one more try."""
        for last_try in (False, True):
            await self.check_spending()
            async with transaction() as session:
                log_id = await execution_log.start(
                    session, self.run_id, agent=self.agent, node=self.node, tool="claude", summary=about or {}
                )
            started = time.perf_counter()
            try:
                result = await call()
            except LLMError as exc:
                await self._log_model_call(log_id, started, exc.model, exc)
                if last_try or not exc.retryable:
                    raise
                continue
            await self._log_model_call(log_id, started, result.model, result)
            return result
        raise AssertionError("unreachable")

    async def check_spending(self) -> None:
        """Call before anything that costs money."""
        async with transaction() as session:
            run = await session.get_one(ResearchRun, self.run_id)
        limit = get_settings().max_run_cost_usd
        if run.estimated_ai_cost + run.estimated_search_cost >= limit:
            raise RunError(f"This run reached its spending limit of ${limit}. Raise CLARO_MAX_RUN_COST_USD to go on.")

    async def _log_model_call(self, log_id: UUID, started: float, model: str | None, outcome: Any) -> None:
        usage = outcome.usage
        failed = isinstance(outcome, LLMError)
        async with transaction() as session:
            billed = model is not None and (usage.prompt_tokens or usage.output_tokens)
            cost = await costs.llm_cost(session, model, usage) if billed and model else None
            summary: dict[str, Any] = {"price_missing": True} if billed and cost is None else {}
            if failed:
                summary["reason"] = outcome.code
            await execution_log.finish(
                session,
                log_id,
                "failed" if failed else "succeeded",
                duration_ms=_elapsed(started),
                summary=summary,
                error=outcome.message if failed else None,
                model=model,
                input_tokens=usage.prompt_tokens,
                output_tokens=usage.output_tokens,
                cost=cost or Decimal(0),
                cost_category="llm",
            )


NodeFunction = Callable[[Any, Step], Awaitable[dict[str, Any]]]


def as_node(deps: Dependencies, agent: Agent, name: str, function: NodeFunction, *, moves_run: bool = True) -> Any:
    """Wrap a step so that its start, end, pause and failure are always logged.

    A step outside the run's own workflow leaves alone where the run stands.
    """

    async def run(state: Any) -> dict[str, Any]:
        step = Step(deps=deps, run_id=UUID(state["research_run_id"]), agent=agent, node=name)
        async with transaction() as session:
            if moves_run:
                here = update(ResearchRun).where(ResearchRun.id == step.run_id).values(current_node=name)
                await session.execute(here)
            log_id = await execution_log.start(session, step.run_id, agent=agent, node=name, summary={})
        started = time.perf_counter()

        async def close(outcome: execution_log.Outcome, error: str | None = None) -> None:
            async with transaction() as session:
                await execution_log.finish(
                    session, log_id, outcome, duration_ms=_elapsed(started), summary=step.summary, error=error
                )

        try:
            result = await function(state, step)
        except GraphInterrupt:
            step.summary["waiting_for"] = "a person"
            await close("skipped")
            raise
        except (RunError, LLMError) as exc:
            await close("failed", str(exc))
            raise
        except Exception as exc:
            await close("failed", f"Unexpected error: {type(exc).__name__}")
            raise
        await close("succeeded")
        return result

    run.__name__ = name
    return run


async def in_parallel[T, R](items: Iterable[T], work: Callable[[T], Awaitable[R]], limit: int) -> list[R]:
    """Run the work on every item, a few at a time. The first error stops the rest and is raised."""
    gate = asyncio.Semaphore(limit)

    async def one(item: T) -> R:
        async with gate:
            return await work(item)

    tasks = [asyncio.create_task(one(item)) for item in items]
    try:
        return await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


def _elapsed(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)
