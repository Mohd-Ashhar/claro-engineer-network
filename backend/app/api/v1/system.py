from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends

from app.db import Session
from app.schemas.common import Envelope, Page
from app.schemas.runs import ExecutionLog, LogStatus, OutboxEvent
from app.security import Admin, Authenticated
from app.services import logs, outbox

router = APIRouter(prefix="/system", tags=["system"])


@router.get("/logs")
async def list_logs(
    _: Authenticated,
    session: Session,
    page: Annotated[Page, Depends()],
    run_id: UUID | None = None,
    status: LogStatus | None = None,
    node: str | None = None,
) -> Envelope[list[ExecutionLog]]:
    items, total = await logs.list_logs(
        session, run_id=run_id, status=status, node=node, offset=page.offset, limit=page.limit
    )
    return Envelope(data=items, meta=page.meta(total))


@router.get("/outbox")
async def list_events(
    _: Authenticated,
    session: Session,
    page: Annotated[Page, Depends()],
    status: Literal["pending", "done", "dead"] | None = None,
) -> Envelope[list[OutboxEvent]]:
    items, total = await outbox.list_events(session, status=status, offset=page.offset, limit=page.limit)
    return Envelope(data=[OutboxEvent.model_validate(e) for e in items], meta=page.meta(total))


@router.post("/outbox/{event_id}/retry", status_code=202)
async def retry_event(event_id: int, _: Admin, session: Session) -> Envelope[None]:
    await outbox.retry_dead(session, event_id)
    return Envelope(data=None)
