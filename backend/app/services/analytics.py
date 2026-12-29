"""Outcomes of campaigns. Every figure is a count of what testers reported or of stored registrations."""

from collections import defaultdict
from collections.abc import Collection, Iterable
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import AppError, not_found, require_no_contact_details
from app.models import BusinessSegment, Campaign, CampaignEvent, CampaignOffer, Registration
from app.schemas import network as schemas
from app.services.campaign_rules import campaign_rules
from app.services.registration_rules import registration_rules

# Campaigns that a person has let go out.
RELEASED = ("approved", "paused", "completed")


# --- Recording ----------------------------------------------------------------


async def _released(session: AsyncSession, campaign_id: UUID) -> Campaign:
    # The lock makes two entries for the same tester queue.
    campaign = await session.get(Campaign, campaign_id, with_for_update=True)
    if campaign is None:
        raise not_found("Campaign")
    if campaign.campaign_status not in RELEASED:
        raise AppError(409, "campaign_not_approved", "Outcomes can be recorded once the campaign has been approved.")
    return campaign


async def record(session: AsyncSession, campaign_id: UUID, user_id: UUID, body: schemas.EventCreate) -> None:
    await _released(session, campaign_id)
    require_no_contact_details(body.comment)
    if body.offer_type and body.offer_type not in await _offer_types(session, campaign_id):
        raise AppError(422, "offer_not_in_campaign", "This campaign does not contain that offer.")
    earlier = set(
        await session.scalars(
            select(CampaignEvent.event_type).where(
                CampaignEvent.campaign_id == campaign_id, CampaignEvent.tester_identifier == body.tester_identifier
            )
        )
    )
    if body.event_type in earlier:
        raise AppError(409, "already_recorded", f"This outcome is already recorded for {body.tester_identifier}.")
    if {body.event_type, *earlier} >= {"joined", "ignored"}:
        raise AppError(409, "outcomes_disagree", f"{body.tester_identifier} cannot have both joined and ignored.")
    details = {"tester_consented": True, "offer_type": body.offer_type, "comment": body.comment or None}
    await session.execute(
        insert(CampaignEvent).values(
            campaign_id=campaign_id,
            event_type=body.event_type,
            tester_identifier=body.tester_identifier,
            recorded_by=user_id,
            event_metadata={k: v for k, v in details.items() if v is not None},
        )
    )


async def remove(session: AsyncSession, campaign_id: UUID, event_id: UUID) -> None:
    """Corrects a wrong entry. What came from a registration cannot be removed here."""
    await _released(session, campaign_id)
    removed = await session.scalar(
        delete(CampaignEvent)
        .where(
            CampaignEvent.id == event_id,
            CampaignEvent.campaign_id == campaign_id,
            CampaignEvent.tester_identifier.is_not(None),
        )
        .returning(CampaignEvent.id)
    )
    if removed is None:
        raise not_found("Outcome")


async def _offer_types(session: AsyncSession, campaign_id: UUID) -> set[str]:
    return set(await session.scalars(select(CampaignOffer.offer_type).where(CampaignOffer.campaign_id == campaign_id)))


# --- Counting -----------------------------------------------------------------


def respond(events: Collection[CampaignEvent], registrations: int) -> schemas.Response:
    """Counts what testers reported. No tester means no rate, not a rate of zero."""
    tests = {(e.campaign_id, e.tester_identifier) for e in events}
    testers = {tester for _, tester in tests}
    by_type = {
        kind: len({(e.campaign_id, e.tester_identifier) for e in events if e.event_type == kind})
        for kind in ("opened", "joined", "ignored")
    }
    return schemas.Response(
        testers=len(testers),
        tests=len(tests),
        **by_type,
        join_rate=_percent(by_type["joined"], len(tests)),
        confidence=registration_rules().confidence(len(testers)) if testers else None,
        registrations=registrations,
    )


def _percent(part: int, whole: int) -> int | None:
    return round(100 * part / whole) if whole else None


def respond_by_offer(
    offers: Iterable[tuple[UUID, str]], events: Collection[CampaignEvent]
) -> list[schemas.OfferResponse]:
    campaigns: dict[str, set[UUID]] = defaultdict(set)
    for campaign_id, kind in offers:
        campaigns[kind].add(campaign_id)
    result = []
    for kind, ids in sorted(campaigns.items()):
        response = respond([e for e in events if e.campaign_id in ids], 0)
        named = {(e.campaign_id, e.tester_identifier) for e in events if e.event_metadata.get("offer_type") == kind}
        result.append(
            schemas.OfferResponse(
                offer_type=kind,
                name=campaign_rules().offer_name(kind),
                campaigns=len(ids),
                tests=response.tests,
                joined=response.joined,
                join_rate=response.join_rate,
                named_most_important=len(named),
            )
        )
    return result


async def _events(session: AsyncSession, *where: Any) -> list[CampaignEvent]:
    return list(
        await session.scalars(
            select(CampaignEvent)
            .where(CampaignEvent.tester_identifier.is_not(None), *where)
            .order_by(CampaignEvent.created_at.desc())
        )
    )


# --- Reading ------------------------------------------------------------------


async def overview(session: AsyncSession) -> schemas.AnalyticsOverview:
    rows = (
        await session.execute(
            select(Campaign, BusinessSegment)
            .join(BusinessSegment, BusinessSegment.id == Campaign.segment_id)
            .where(Campaign.campaign_status.in_(RELEASED))
            .order_by(Campaign.approved_at.desc())
        )
    ).all()
    counts = await session.execute(select(Registration.campaign_id, func.count()).group_by(Registration.campaign_id))
    registrations = {campaign_id: count for campaign_id, count in counts}
    events = await _events(session)
    offers = await session.execute(
        select(CampaignOffer.campaign_id, CampaignOffer.offer_type)
        .join(Campaign, Campaign.id == CampaignOffer.campaign_id)
        .where(Campaign.campaign_status.in_(RELEASED))
    )

    def of(ids: set[UUID]) -> schemas.Response:
        return respond([e for e in events if e.campaign_id in ids], sum(registrations.get(i, 0) for i in ids))

    segments: dict[str, set[UUID]] = defaultdict(set)
    names = {}
    for campaign, segment in rows:
        segments[segment.segment_key].add(campaign.id)
        names[segment.segment_key] = segment.segment_name
    return schemas.AnalyticsOverview(
        total=of({c.id for c, _ in rows}),
        campaigns=[
            schemas.CampaignResponse(
                campaign_id=campaign.id,
                campaign_name=campaign.campaign_name,
                segment_key=segment.segment_key,
                segment_name=segment.segment_name,
                status=campaign.campaign_status,
                response=of({campaign.id}),
            )
            for campaign, segment in rows
        ],
        segments=[
            schemas.SegmentResponse(segment_key=key, segment_name=names[key], campaigns=len(ids), response=of(ids))
            for key, ids in sorted(segments.items())
        ],
        offers=respond_by_offer([(campaign_id, kind) for campaign_id, kind in offers], events),
    )


async def of_campaign(session: AsyncSession, campaign_id: UUID) -> schemas.CampaignAnalytics:
    campaign = await session.get(Campaign, campaign_id)
    if campaign is None:
        raise not_found("Campaign")
    events = await _events(session, CampaignEvent.campaign_id == campaign_id)
    registrations = await session.scalar(
        select(func.count()).select_from(Registration).where(Registration.campaign_id == campaign_id)
    )
    return schemas.CampaignAnalytics(
        campaign_id=campaign.id,
        campaign_name=campaign.campaign_name,
        can_record=campaign.campaign_status in RELEASED,
        response=respond(events, registrations or 0),
        offers=respond_by_offer([(campaign_id, k) for k in await _offer_types(session, campaign_id)], events),
        events=[
            schemas.CampaignEvent(
                id=e.id,
                tester_identifier=e.tester_identifier or "",
                event_type=e.event_type,
                offer_type=e.event_metadata.get("offer_type"),
                comment=e.event_metadata.get("comment"),
                created_at=e.created_at,
            )
            for e in events
        ],
    )
