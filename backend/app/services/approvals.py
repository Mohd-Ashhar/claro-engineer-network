"""Decisions by a reviewer. The only code that approves, rejects or sends back a campaign.

A decision, its place in the history, the money it commits and the event that wakes the workflow are
saved in one transaction. If any of them fails, none is saved.
"""

from dataclasses import asdict
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import AppError, not_found, require_no_contact_details
from app.models import Approval, Campaign, User
from app.schemas.campaigns import Decision
from app.services import campaigns, outbox
from app.services.wording import tidy

_STATUS_NAMES = {
    "draft": "still a draft",
    "needs_revision": "being revised",
    "approved": "already approved",
    "rejected": "already rejected",
    "paused": "already approved",
    "completed": "already completed",
}


async def approve(
    session: AsyncSession, campaign_id: UUID, reviewer_id: UUID, *, version: int, comments: str | None
) -> None:
    campaign = await _open_for_decision(session, campaign_id, version)
    # Checked again now: the rules or the free budget may have changed since it was submitted.
    if problems := await campaigns.review(session, campaign, await campaigns.uncommitted_budget(session)):
        code = "budget_exceeded" if {p.code for p in problems} == {"budget_exceeded"} else "campaign_has_problems"
        raise AppError(409, code, " ".join(p.message for p in problems), [asdict(p) for p in problems])
    # Sets the status and commits the budget. It works out every figure again from the stored offers.
    await session.execute(select(func.commit_campaign_budget(campaign_id, reviewer_id, version)))
    await session.refresh(campaign)
    await _record(session, campaign, reviewer_id, "approved", "approved", comments)


async def reject(session: AsyncSession, campaign_id: UUID, reviewer_id: UUID, *, version: int, comments: str) -> None:
    campaign = await _open_for_decision(session, campaign_id, version)
    campaign.campaign_status = "rejected"
    await _record(session, campaign, reviewer_id, "rejected", "rejected", comments)


async def request_revision(
    session: AsyncSession, campaign_id: UUID, reviewer_id: UUID, *, version: int, comments: str
) -> None:
    campaign = await _open_for_decision(session, campaign_id, version)
    campaign.campaign_status = "needs_revision"
    await _record(session, campaign, reviewer_id, "requested_revision", "needs_revision", comments)


async def _open_for_decision(session: AsyncSession, campaign_id: UUID, version: int) -> Campaign:
    campaign = await session.get(Campaign, campaign_id, with_for_update=True)
    if campaign is None:
        raise not_found("Campaign")
    if campaign.campaign_status != "pending_approval":
        state = _STATUS_NAMES[campaign.campaign_status]
        raise AppError(409, "invalid_transition", f"This campaign is {state}, so it cannot be decided now.")
    if campaign.version != version:
        raise AppError(409, "stale_version", "The campaign changed after you opened it. Review the latest version.")
    return campaign


async def _record(
    session: AsyncSession, campaign: Campaign, reviewer_id: UUID, action: str, status: str, comments: str | None
) -> None:
    require_no_contact_details(comments)
    decision_id = uuid4()
    session.add(
        Approval(
            id=decision_id,
            campaign_id=campaign.id,
            reviewer_id=reviewer_id,
            action=action,
            comments=tidy(comments) if comments else None,
            campaign_version=campaign.version,
            previous_status="pending_approval",
            new_status=status,
        )
    )
    await session.flush()
    # A campaign that goes back to the operator is not decided, so the workflow keeps waiting.
    if action != "requested_revision":
        await outbox.enqueue(
            session,
            run_id=campaign.research_run_id,
            event_type="campaign_decided",
            dedupe_key=f"campaign_decided:{decision_id}",
            payload={"campaign_id": str(campaign.id)},
        )


async def history(session: AsyncSession, campaign_id: UUID) -> list[Decision]:
    rows = await session.execute(
        select(Approval, func.coalesce(User.full_name, User.email))
        .join(User, User.id == Approval.reviewer_id)
        .where(Approval.campaign_id == campaign_id)
        .order_by(Approval.created_at.desc())
    )
    return [
        Decision(
            action=a.action,
            comments=a.comments,
            campaign_version=a.campaign_version,
            reviewer=name,
            created_at=a.created_at,
        )
        for a, name in rows
    ]
