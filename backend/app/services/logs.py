"""Reads the execution log."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AgentExecutionLog as Log
from app.schemas.runs import ExecutionLog


async def list_logs(
    session: AsyncSession,
    *,
    run_id: UUID | None = None,
    status: str | None = None,
    node: str | None = None,
    offset: int,
    limit: int,
) -> tuple[list[ExecutionLog], int]:
    wanted = {Log.research_run_id: run_id, Log.execution_status: status, Log.node_name: node}
    where = [column == value for column, value in wanted.items() if value is not None]
    total = await session.scalar(select(func.count()).select_from(Log).where(*where)) or 0
    rows = await session.scalars(
        select(Log).where(*where).order_by(Log.created_at.desc(), Log.id).offset(offset).limit(limit)
    )
    return [ExecutionLog.model_validate(r) for r in rows], total
