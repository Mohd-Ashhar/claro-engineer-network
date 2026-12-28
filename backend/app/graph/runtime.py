"""What every workflow step shares: logging, model calls and error handling."""

import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from langgraph.errors import GraphInterrupt
from pydantic import BaseModel
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import transaction
from app.graph.state import AcquisitionState
from app.llm.base import Effort, LLMError, LLMProvider, Task, load_prompt
from app.models import ResearchRun
from app.services import costs, execution_log
from app.services.redaction import RedactedDocument

Agent = Literal["scout", "analyst", "campaign", "system"]


class RunError(Exception):
    """Stops the run. The message is shown to the operator."""


@dataclass(frozen=True)
class Dependencies:
    llm: LLMProvider


@dataclass
class Step:
    """One execution of one workflow step."""

    deps: Dependencies
    run_id: UUID
    agent: Agent
    node: str
    # Shown in the execution log when the step finishes.
    summary: dict[str, Any] = field(default_factory=dict)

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
        """Call the model, log it and record its cost. An unusable reply gets one more try."""
        for last_try in (False, True):
            async with transaction() as session:
                await self._check_spending(session)
                log_id = await execution_log.start(
                    session, self.run_id, agent=self.agent, node=self.node, tool="claude", summary=about or {}
                )
            started = time.perf_counter()
            try:
                result = await self.deps.llm.structured(
                    task=task,
                    system=load_prompt(prompt_name),
                    prompt=prompt,
                    schema=schema,
                    documents=documents,
                    effort=effort,
                )
            except LLMError as exc:
                await self._log_model_call(log_id, started, exc.model, exc)
                if last_try or not exc.retryable:
                    raise
                continue
            await self._log_model_call(log_id, started, result.model, result)
            return result.data
        raise AssertionError("unreachable")

    async def _check_spending(self, session: AsyncSession) -> None:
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


NodeFunction = Callable[[AcquisitionState, Step], Awaitable[dict[str, Any]]]


def as_node(
    deps: Dependencies, agent: Agent, name: str, function: NodeFunction
) -> Callable[[AcquisitionState], Awaitable[dict[str, Any]]]:
    """Wrap a step so that its start, end, pause and failure are always logged."""

    async def run(state: AcquisitionState) -> dict[str, Any]:
        step = Step(deps=deps, run_id=UUID(state["research_run_id"]), agent=agent, node=name)
        async with transaction() as session:
            await session.execute(update(ResearchRun).where(ResearchRun.id == step.run_id).values(current_node=name))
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


def _elapsed(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)
