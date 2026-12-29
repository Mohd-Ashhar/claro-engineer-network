from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends

from app.db import Session
from app.errors import not_found
from app.models import ResearchRun
from app.schemas.businesses import Source
from app.schemas.common import Envelope, Page
from app.schemas.runs import ExecutionLog, PlanConfirm, RunDetail, RunListItem
from app.security import Admin, Authenticated, Operator
from app.services import business_views, logs, retention, runs

router = APIRouter(prefix="/runs", tags=["runs"])


@router.get("")
async def list_runs(
    _: Authenticated, session: Session, page: Annotated[Page, Depends()]
) -> Envelope[list[RunListItem]]:
    items, total = await runs.list_runs(session, offset=page.offset, limit=page.limit)
    return Envelope(data=items, meta=page.meta(total))


@router.get("/{run_id}")
async def get_run(run_id: UUID, _: Authenticated, session: Session) -> Envelope[RunDetail]:
    return Envelope(data=await runs.run_detail(session, run_id))


@router.get("/{run_id}/logs")
async def run_logs(
    run_id: UUID, _: Authenticated, session: Session, page: Annotated[Page, Depends()]
) -> Envelope[list[ExecutionLog]]:
    if await session.get(ResearchRun, run_id) is None:
        raise not_found("Research run")
    items, total = await logs.list_logs(session, run_id=run_id, offset=page.offset, limit=page.limit)
    return Envelope(data=items, meta=page.meta(total))


@router.get("/{run_id}/sources")
async def run_sources(
    run_id: UUID,
    _: Authenticated,
    session: Session,
    page: Annotated[Page, Depends()],
    status: Literal["pending", "extracted", "no_business", "failed", "blocked"] | None = None,
) -> Envelope[list[Source]]:
    items, total = await business_views.run_sources(
        session, run_id, status=status, offset=page.offset, limit=page.limit
    )
    return Envelope(data=items, meta=page.meta(total))


@router.post("/{run_id}/confirm-plan")
async def confirm_plan(run_id: UUID, body: PlanConfirm, user: Operator, session: Session) -> Envelope[RunDetail]:
    queries = None if body.queries is None else [q.planned() for q in body.queries]
    await runs.confirm_plan(session, run_id, user.id, queries)
    return Envelope(data=await runs.run_detail(session, run_id))


@router.post("/{run_id}/cancel")
async def cancel(run_id: UUID, _: Operator, session: Session) -> Envelope[RunDetail]:
    await runs.cancel(session, run_id)
    return Envelope(data=await runs.run_detail(session, run_id))


@router.post("/{run_id}/resume")
async def resume(run_id: UUID, _: Operator, session: Session) -> Envelope[RunDetail]:
    await runs.resume_failed(session, run_id)
    return Envelope(data=await runs.run_detail(session, run_id))


@router.post("/{run_id}/mark-reviewed")
async def mark_reviewed(run_id: UUID, user: Admin, session: Session) -> Envelope[RunDetail]:
    """Closes the research. What it collected is deleted 30 days later."""
    await retention.mark_reviewed(session, run_id, user.id)
    return Envelope(data=await runs.run_detail(session, run_id))


@router.post("/{run_id}/undo-review")
async def undo_review(run_id: UUID, _: Admin, session: Session) -> Envelope[RunDetail]:
    await retention.undo_review(session, run_id)
    return Envelope(data=await runs.run_detail(session, run_id))
