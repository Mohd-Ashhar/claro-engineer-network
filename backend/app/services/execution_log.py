"""Records what each workflow step and tool call did, how long it took and what it cost."""

from decimal import Decimal
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AgentExecutionLog as Log
from app.models import ResearchRun
from app.services.redaction import clean, redact_value

Outcome = Literal["succeeded", "failed", "skipped"]
INTERRUPTED = "Stopped before finishing."


async def start(
    session: AsyncSession, run_id: UUID, *, agent: str, node: str, tool: str | None = None, summary: dict[str, Any]
) -> UUID:
    earlier = await session.scalar(
        select(func.count())
        .select_from(Log)
        .where(Log.research_run_id == run_id, Log.node_name == node, Log.tool_name.is_(None))
    )
    log_id = uuid4()
    await session.execute(
        insert(Log).values(
            id=log_id,
            research_run_id=run_id,
            agent_name=agent,
            node_name=node,
            tool_name=tool,
            input_summary=redact_value(summary),
            execution_status="started",
            # A tool call belongs to the step attempt that is already under way.
            attempt=max(1, (earlier or 0) + (1 if tool is None else 0)),
        )
    )
    return log_id


async def finish(
    session: AsyncSession,
    log_id: UUID,
    outcome: Outcome,
    *,
    duration_ms: int,
    summary: dict[str, Any] | None = None,
    error: str | None = None,
    model: str | None = None,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cost: Decimal = Decimal(0),
    cost_category: Literal["llm", "search", "none"] = "none",
) -> None:
    """Close the entry and add its cost to the run in the same transaction."""
    run_id = await session.scalar(
        update(Log)
        .where(Log.id == log_id, Log.execution_status == "started")
        .values(
            execution_status=outcome,
            duration_ms=duration_ms,
            output_summary=redact_value(summary or {}),
            error_message=clean(error)[:1000] if error else None,
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            estimated_cost=cost,
            cost_category=cost_category,
        )
        .returning(Log.research_run_id)
    )
    if run_id is None:
        return
    await session.execute(
        update(ResearchRun)
        .where(ResearchRun.id == run_id)
        .values(
            total_tokens=ResearchRun.total_tokens + input_tokens + output_tokens,
            estimated_ai_cost=ResearchRun.estimated_ai_cost + (cost if cost_category == "llm" else 0),
            estimated_search_cost=ResearchRun.estimated_search_cost + (cost if cost_category == "search" else 0),
            total_errors=ResearchRun.total_errors + (1 if outcome == "failed" else 0),
        )
    )


async def close_interrupted(session: AsyncSession, run_id: UUID) -> None:
    """Entries left open by a worker that stopped."""
    await session.execute(
        update(Log)
        .where(Log.research_run_id == run_id, Log.execution_status == "started")
        .values(execution_status="failed", error_message=INTERRUPTED)
    )
