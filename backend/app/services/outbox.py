"""Transactional outbox: an event is written in the same transaction as the decision it reports.

Delivery is at least once. That is safe because an event is only a wake-up: the
workflow reads the current state from the database and ignores the event's content.
"""

from datetime import timedelta
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.errors import AppError, not_found
from app.models import WorkflowEvent
from app.services.redaction import clean

EventType = Literal["plan_confirmed", "campaign_decided", "learning_requested"]
_LOCK = timedelta(seconds=60)
_MAX_DELAY_SECONDS = 300


async def enqueue(
    session: AsyncSession, *, run_id: UUID, event_type: EventType, dedupe_key: str, payload: dict[str, Any]
) -> bool:
    """Add an event. Returns False if the same decision was already recorded."""
    added = await session.scalar(
        insert(WorkflowEvent)
        .values(research_run_id=run_id, event_type=event_type, dedupe_key=dedupe_key, payload=payload)
        .on_conflict_do_nothing(index_elements=["dedupe_key"])
        .returning(WorkflowEvent.id)
    )
    return added is not None


async def claim(session: AsyncSession) -> WorkflowEvent | None:
    """Take the oldest event that is due. Other workers skip it until the lock expires."""
    now = func.now()
    event = await session.scalar(
        select(WorkflowEvent)
        .where(
            WorkflowEvent.status == "pending",
            WorkflowEvent.available_at <= now,
            or_(WorkflowEvent.locked_until.is_(None), WorkflowEvent.locked_until < now),
        )
        .order_by(WorkflowEvent.available_at, WorkflowEvent.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if event is not None:
        await session.execute(
            update(WorkflowEvent).where(WorkflowEvent.id == event.id).values(locked_until=now + _LOCK)
        )
    return event


async def extend_lock(session: AsyncSession, event_id: int) -> None:
    await session.execute(
        update(WorkflowEvent)
        .where(WorkflowEvent.id == event_id, WorkflowEvent.status == "pending")
        .values(locked_until=func.now() + _LOCK)
    )


async def mark_done(session: AsyncSession, event_id: int) -> None:
    await session.execute(
        update(WorkflowEvent)
        .where(WorkflowEvent.id == event_id)
        .values(status="done", processed_at=func.now(), locked_until=None, last_error=None)
    )


async def defer(session: AsyncSession, event_id: int, seconds: float) -> None:
    """The run is busy. Try again soon; this does not count as a failure."""
    await session.execute(
        update(WorkflowEvent)
        .where(WorkflowEvent.id == event_id)
        .values(available_at=func.now() + timedelta(seconds=seconds), locked_until=None)
    )


async def mark_failed(session: AsyncSession, event_id: int, error: str) -> bool:
    """Schedule another attempt with a growing delay. Returns True once the event is dead."""
    event = await session.get_one(WorkflowEvent, event_id, with_for_update=True)
    event.attempts += 1
    event.last_error = clean(error)[:500]
    event.locked_until = None
    if event.attempts >= get_settings().outbox_max_attempts:
        event.status = "dead"
    else:
        delay = min(2**event.attempts, _MAX_DELAY_SECONDS)
        await session.execute(
            update(WorkflowEvent)
            .where(WorkflowEvent.id == event_id)
            .values(available_at=func.now() + timedelta(seconds=delay))
        )
    return event.status == "dead"


async def give_up(session: AsyncSession, event_id: int, error: str) -> None:
    """Trying again by itself would not help, or would cost money. A person decides."""
    await session.execute(
        update(WorkflowEvent)
        .where(WorkflowEvent.id == event_id)
        .values(status="dead", attempts=WorkflowEvent.attempts + 1, last_error=clean(error)[:500], locked_until=None)
    )


async def list_events(
    session: AsyncSession, *, status: str | None, offset: int, limit: int
) -> tuple[list[WorkflowEvent], int]:
    where = [WorkflowEvent.status == status] if status else []
    total = await session.scalar(select(func.count()).select_from(WorkflowEvent).where(*where)) or 0
    rows = await session.scalars(
        select(WorkflowEvent).where(*where).order_by(WorkflowEvent.id.desc()).offset(offset).limit(limit)
    )
    return list(rows), total


async def retry_dead(session: AsyncSession, event_id: int) -> None:
    event = await session.get(WorkflowEvent, event_id, with_for_update=True)
    if event is None:
        raise not_found("Event")
    if event.status != "dead":
        raise AppError(409, "not_dead", "Only an event that has stopped retrying can be retried by hand.")
    await session.execute(
        update(WorkflowEvent)
        .where(WorkflowEvent.id == event_id)
        .values(status="pending", attempts=0, available_at=func.now(), locked_until=None)
    )
