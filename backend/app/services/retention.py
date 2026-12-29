"""Deletes what a research run collected, 30 days after a person has marked the run as reviewed.

Deleted: sources, quotes, scores, businesses that no other run found, registrations and the text of the logs.
Kept: the goal, the campaigns with their decisions, the money, the costs, the anonymous outcomes of testers and
the results of the evaluation. The figures of the run are saved first, because they are counted from the rows.
"""

import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import CursorResult, delete, exists, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.config import get_settings
from app.errors import AppError, not_found
from app.models import (
    AgentExecutionLog,
    AiEvaluation,
    Business,
    BusinessEvidence,
    BusinessSegment,
    Campaign,
    DuplicateCandidate,
    Registration,
    ResearchRun,
    RunBusiness,
    SearchQuery,
    SegmentMember,
    SourceDocument,
    VerificationResult,
    WorkflowEvent,
)
from app.services import runs
from app.services.businesses import merge_one_at_a_time

UNDECIDED = ("pending_approval", "needs_revision")


async def mark_reviewed(session: AsyncSession, run_id: UUID, user_id: UUID) -> None:
    """Starts the 30 days. From here on nothing new can be started from the run."""
    run = await _locked(session, run_id)
    if run.reviewed_at is not None:
        raise AppError(409, "already_reviewed", "This research has already been marked as reviewed.")
    undecided = await session.scalar(
        select(func.count())
        .select_from(Campaign)
        .where(Campaign.research_run_id == run_id, Campaign.campaign_status.in_(UNDECIDED))
    )
    if undecided:
        raise AppError(409, "campaigns_undecided", "Decide on every campaign of this research first.")
    if run.status in runs.ACTIVE:
        raise AppError(409, "still_active", "This research has not ended yet.")
    run.reviewed_by, run.reviewed_at = user_id, datetime.now(UTC)
    run.purge_after = run.reviewed_at + timedelta(days=get_settings().retention_days)
    await session.flush()


async def undo_review(session: AsyncSession, run_id: UUID) -> None:
    run = await _locked(session, run_id)
    if run.reviewed_at is None:
        raise AppError(409, "not_reviewed", "This research has not been marked as reviewed.")
    if run.purged_at is not None:
        raise AppError(409, "data_deleted", "The data of this research has already been deleted.")
    run.reviewed_by = run.reviewed_at = run.purge_after = None
    await session.flush()


async def _locked(session: AsyncSession, run_id: UUID) -> ResearchRun:
    run = await session.get(ResearchRun, run_id, with_for_update=True)
    if run is None:
        raise not_found("Research run")
    return run


async def require_open(session: AsyncSession, run_id: UUID) -> None:
    """Refuses work that would add to a run whose data is about to be deleted."""
    # The lock keeps the review from being recorded until this transaction ends.
    run = await session.get_one(ResearchRun, run_id, with_for_update={"read": True}, populate_existing=True)
    if run.reviewed_at is not None:
        raise AppError(409, "run_reviewed", "This research is closed: it has been marked as reviewed.")


def _is_due() -> Any:
    return (ResearchRun.purge_after <= func.now()) & ResearchRun.purged_at.is_(None)


async def due(session: AsyncSession) -> list[UUID]:
    return list(await session.scalars(select(ResearchRun.id).where(_is_due()).order_by(ResearchRun.purge_after)))


async def purge(session: AsyncSession, run_id: UUID) -> dict[str, int] | None:
    """Delete the data of one run. None if it is not due or another worker is at it."""
    run = await session.scalar(
        select(ResearchRun)
        .options(joinedload(ResearchRun.goal, innerjoin=True))
        .where(ResearchRun.id == run_id, _is_due())
        .with_for_update(of=ResearchRun, skip_locked=True)
    )
    if run is None:
        return None
    figures = await runs.metrics(session, run)
    counts = {
        "registrations": await _close_campaigns(session, run_id),
        **await _delete_research(session, run_id),
    }
    await _blank_texts(session, run_id)
    run.final_metrics, run.purged_at = figures.model_dump(mode="json"), datetime.now(UTC)
    session.add(
        AgentExecutionLog(
            research_run_id=run_id,
            agent_name="System",
            node_name="retention",
            execution_status="succeeded",
            output_summary={f"{name}_deleted": count for name, count in counts.items()},
        )
    )
    await session.flush()
    return counts


async def _close_campaigns(session: AsyncSession, run_id: UUID) -> int:
    """Close the registration pages first, so that nobody can register behind the deletion."""
    of_run = select(Campaign.id).where(Campaign.research_run_id == run_id)
    await session.execute(
        update(Campaign)
        .where(Campaign.research_run_id == run_id, Campaign.campaign_status.in_(("approved", "paused")))
        .values(campaign_status="completed")
    )
    # Points and the "joined" event go with the registration.
    return await _delete(session, Registration, Registration.campaign_id.in_(of_run))


async def _delete_research(session: AsyncSession, run_id: UUID) -> dict[str, int]:
    await merge_one_at_a_time(session)
    linked = select(RunBusiness.business_id).where(RunBusiness.research_run_id == run_id)
    family = select(Business.id).where(Business.id.in_(linked)).cte("family", recursive=True)
    family = family.union(select(Business.id).where(Business.merged_into_id == family.c.id))
    # Another run may be finding one of these right now. Once they are locked, its link is visible or not yet made.
    # Merged records come first, in the order in which that run locks them.
    records = list(
        await session.scalars(
            select(Business.id)
            .where(Business.id.in_(select(family.c.id)))
            .order_by(Business.merged_into_id.is_(None), Business.id)
            .with_for_update()
        )
    )

    in_segment = select(func.count()).select_from(SegmentMember).where(SegmentMember.segment_id == BusinessSegment.id)
    of_run = BusinessSegment.research_run_id == run_id
    await session.execute(
        update(BusinessSegment)
        .where(of_run)
        .values(members_deleted=in_segment.correlate(BusinessSegment).scalar_subquery())
        .execution_options(synchronize_session=False)
    )
    await _delete(session, SegmentMember, SegmentMember.segment_id.in_(select(BusinessSegment.id).where(of_run)))

    evidence = await _delete(session, BusinessEvidence, BusinessEvidence.research_run_id == run_id)
    for owned in (VerificationResult, DuplicateCandidate, RunBusiness, WorkflowEvent):
        await _delete(session, owned, owned.research_run_id == run_id)
    sources = await _delete(session, SourceDocument, SourceDocument.research_run_id == run_id)
    await _delete(session, SearchQuery, SearchQuery.research_run_id == run_id)

    # Records merged into a deleted one go with it. A link always belongs to the record that was kept.
    used = exists().where(RunBusiness.business_id == Business.id)
    businesses = await _delete(session, Business, Business.id.in_(records), Business.merged_into_id.is_(None), ~used)
    await _use_latest_scores(session, records)
    return {"sources": sources, "quotes": evidence, "businesses": businesses}


async def _use_latest_scores(session: AsyncSession, ids: list[UUID]) -> None:
    """A business that another run also found shows that run's scores, or none."""
    result = VerificationResult
    latest = {
        r.business_id: r
        for r in await session.scalars(
            select(result).where(result.business_id.in_(ids)).order_by(result.verified_at, result.id)
        )
    }
    kept = await session.scalars(
        select(Business).where(Business.id.in_(ids), Business.merged_into_id.is_(None)).with_for_update()
    )
    for business in kept:
        score = latest.get(business.id)
        business.evidence_trust_score = score.evidence_trust_score if score else None
        business.partnership_fit_score = score.partnership_fit_score if score else None
        business.verification_status = score.verification_status if score else "unverified"
        business.last_verified_at = score.verified_at if score else None
    await session.flush()


async def _blank_texts(session: AsyncSession, run_id: UUID) -> None:
    """Times, tokens and costs stay. What the entries say about businesses goes."""
    log = AgentExecutionLog
    await session.execute(
        update(log).where(log.research_run_id == run_id).values(input_summary={}, output_summary={}, error_message=None)
    )
    await session.execute(
        update(AiEvaluation)
        .where(AiEvaluation.research_run_id == run_id)
        .values(ai_output={}, evaluator_notes=None, business_id=None)
    )


async def _delete(session: AsyncSession, model: Any, *where: Any) -> int:
    done = await session.execute(delete(model).where(*where).execution_options(synchronize_session=False))
    return done.rowcount if isinstance(done, CursorResult) else 0


def delete_old_searches(folder: Path | None) -> int:
    """Saved search results are copies of what the sources said, so they are not kept longer either."""
    if folder is None or not folder.is_dir():
        return 0
    oldest = time.time() - timedelta(days=get_settings().retention_days).total_seconds()
    old = [path for path in folder.glob("*.json") if path.stat().st_mtime < oldest]
    for path in old:
        path.unlink(missing_ok=True)
    return len(old)
