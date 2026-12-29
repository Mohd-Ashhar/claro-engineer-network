"""Reads campaigns for the screens."""

from collections.abc import Sequence
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import not_found
from app.models import (
    AcquisitionGoal,
    BudgetPool,
    Business,
    BusinessSegment,
    Campaign,
    CampaignMessage,
    CampaignOffer,
    Registration,
    ResearchRun,
    RunBusiness,
    SegmentMember,
    VerificationResult,
)
from app.schemas import campaigns as schemas
from app.services import approvals, invitations
from app.services.budget import MAX_REWARD_PER_ENGINEER
from app.services.campaign_rules import campaign_rules
from app.services.campaigns import EDITABLE
from app.services.segmentation import segment_of

_AUDIENCE_SIZE = (
    select(func.count())
    .select_from(SegmentMember)
    .where(SegmentMember.segment_id == Campaign.segment_id)
    .correlate(Campaign)
    .scalar_subquery()
) + BusinessSegment.members_deleted


async def list_campaigns(
    session: AsyncSession, *, run_id: UUID | None, status: str | None, offset: int, limit: int
) -> tuple[list[schemas.CampaignListItem], int]:
    where: list[ColumnElement[bool]] = []
    if run_id:
        where.append(Campaign.research_run_id == run_id)
    if status:
        where.append(Campaign.campaign_status == status)
    total = await session.scalar(select(func.count()).select_from(Campaign).where(*where)) or 0
    rows = await session.execute(
        select(Campaign, BusinessSegment, _AUDIENCE_SIZE)
        .join(BusinessSegment, BusinessSegment.id == Campaign.segment_id)
        .where(*where)
        .order_by(Campaign.created_at.desc(), BusinessSegment.segment_key)
        .offset(offset)
        .limit(limit)
    )
    return [schemas.CampaignListItem(**_item(*row)) for row in rows], total


def _item(campaign: Campaign, segment: BusinessSegment, audience_size: int) -> dict[str, Any]:
    return {
        "id": campaign.id,
        "run_id": campaign.research_run_id,
        "campaign_name": campaign.campaign_name,
        "segment_key": segment.segment_key,
        "segment_name": segment.segment_name,
        "audience_size": audience_size,
        "status": campaign.campaign_status,
        "version": campaign.version,
        "open_problems": len(campaign.problems),
        "proposed_budget": campaign.proposed_budget,
        "committed_budget": campaign.committed_budget,
        "created_at": campaign.created_at,
        "updated_at": campaign.updated_at,
    }


async def campaign_detail(session: AsyncSession, campaign_id: UUID) -> schemas.CampaignDetail:
    row = (
        await session.execute(
            select(Campaign, BusinessSegment, _AUDIENCE_SIZE, AcquisitionGoal.original_goal, ResearchRun.purged_at)
            .join(BusinessSegment, BusinessSegment.id == Campaign.segment_id)
            .join(ResearchRun, ResearchRun.id == Campaign.research_run_id)
            .join(AcquisitionGoal, AcquisitionGoal.id == ResearchRun.goal_id)
            .where(Campaign.id == campaign_id)
        )
    ).one_or_none()
    if row is None:
        raise not_found("Campaign")
    campaign, segment, size, goal, deleted_at = row
    rules = campaign_rules()
    offers = list(
        await session.scalars(
            select(CampaignOffer).where(CampaignOffer.campaign_id == campaign_id).order_by(CampaignOffer.offer_type)
        )
    )
    messages = await session.scalars(
        select(CampaignMessage)
        .where(CampaignMessage.campaign_id == campaign_id)
        .order_by(CampaignMessage.language, CampaignMessage.message_type)
    )
    return schemas.CampaignDetail(
        **_item(campaign, segment, size),
        goal=goal,
        segment_description=segment.segment_description,
        campaign_angle=campaign.campaign_angle,
        value_proposition=campaign.value_proposition,
        target_audience=campaign.target_audience,
        campaign_objective=campaign.campaign_objective,
        rationale=campaign.rationale,
        can_change=campaign.campaign_status in EDITABLE,
        problems=[schemas.CampaignProblem(**p) for p in campaign.problems],
        audience=await _audience(session, campaign),
        messages=[schemas.CampaignMessage.model_validate(m) for m in messages],
        offers=[
            schemas.CampaignOffer(
                offer_type=o.offer_type,
                name=rules.offers[o.offer_type].name,
                paid_in_cash=rules.offers[o.offer_type].cash,
                offer_description=o.offer_description,
                reward_per_engineer=o.reward_per_engineer,
                target_participants=o.target_participants,
                total_allocated_budget=o.total_allocated_budget,
                eligibility_conditions=o.eligibility_conditions,
            )
            for o in offers
        ],
        budget=await _budget(session, campaign, offers),
        offer_options=[
            schemas.OfferOption(offer_type=kind, name=r.name, what=r.what, paid_in_cash=r.cash, enabled=r.enabled)
            for kind, r in rules.offers.items()
        ],
        conditions=list(rules.conditions.values()),
        decisions=await approvals.history(session, campaign_id),
        registration_link=await _registration_link(session, campaign_id),
        data_deleted_at=deleted_at,
    )


async def _registration_link(session: AsyncSession, campaign_id: UUID) -> schemas.RegistrationLink | None:
    found = await invitations.link_of(session, campaign_id)
    if found is None:
        return None
    invitation, url = found
    count = await session.scalar(
        select(func.count()).select_from(Registration).where(Registration.campaign_id == campaign_id)
    )
    return schemas.RegistrationLink(url=url, activated_at=invitation.activated_at, registrations=count or 0)


async def _audience(session: AsyncSession, campaign: Campaign) -> list[schemas.AudienceMember]:
    rows = await session.execute(
        select(SegmentMember.fit_reason, Business, RunBusiness.area_match, VerificationResult)
        .join(Business, Business.id == SegmentMember.business_id)
        .join(
            RunBusiness,
            and_(RunBusiness.business_id == Business.id, RunBusiness.research_run_id == campaign.research_run_id),
        )
        .join(
            VerificationResult,
            and_(
                VerificationResult.business_id == Business.id,
                VerificationResult.research_run_id == campaign.research_run_id,
            ),
        )
        .where(SegmentMember.segment_id == campaign.segment_id)
        .order_by(VerificationResult.evidence_trust_score.desc(), func.lower(Business.canonical_name))
    )
    return [
        schemas.AudienceMember(
            business_id=business.id,
            name=business.canonical_name,
            town=business.city,
            area_match=area_match,
            evidence_trust_score=result.evidence_trust_score,
            partnership_fit_score=result.partnership_fit_score,
            verification_status=result.verification_status,
            fit_reason=reason,
            still_qualifies=segment_of(result.verification_status, result.fit_breakdown) is not None,
        )
        for reason, business, area_match, result in rows
    ]


async def _budget(session: AsyncSession, campaign: Campaign, offers: Sequence[CampaignOffer]) -> schemas.CampaignBudget:
    pool = (await session.scalars(select(BudgetPool).where(BudgetPool.name == "global"))).one()
    others = await session.scalar(
        select(func.coalesce(func.sum(Campaign.proposed_budget), 0)).where(
            Campaign.campaign_status == "pending_approval", Campaign.id != campaign.id
        )
    )
    required = sum((o.total_allocated_budget for o in offers), Decimal(0))
    # An approved campaign is already part of what is committed.
    remaining = pool.total_limit - pool.committed_amount + campaign.committed_budget
    return schemas.CampaignBudget(
        required=required,
        reward_per_engineer=sum((o.reward_per_engineer for o in offers), Decimal(0)),
        reward_limit=MAX_REWARD_PER_ENGINEER,
        total_limit=pool.total_limit,
        committed=pool.committed_amount,
        remaining=remaining,
        remaining_after=remaining - required,
        others_awaiting=others or Decimal(0),
    )
