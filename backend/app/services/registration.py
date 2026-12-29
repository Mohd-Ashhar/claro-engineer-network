"""The public registration page of an approved campaign."""

import logging
from uuid import UUID, uuid4

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import AppError, not_found
from app.models import Campaign, CampaignEvent, CampaignMessage, CampaignOffer, LeaderboardPoint, Registration
from app.schemas import network as schemas
from app.services import invitations
from app.services.campaign_rules import campaign_rules
from app.services.geography import coverage_message, geography
from app.services.redaction import redact_text
from app.services.registration_rules import registration_rules

logger = logging.getLogger(__name__)


async def _open_campaign(session: AsyncSession, token: str) -> Campaign:
    """One answer for a wrong link and for a campaign that is not approved: neither says that the other exists."""
    campaign = await invitations.campaign_for(session, token)
    if campaign is None:
        raise AppError(404, "invitation_not_found", "This invitation is not available.")
    return campaign


async def join_page(session: AsyncSession, token: str) -> schemas.JoinPage:
    campaign, rules, offer_rules = await _open_campaign(session, token), registration_rules(), campaign_rules()
    area = geography()
    messages = await session.scalars(
        select(CampaignMessage).where(
            CampaignMessage.campaign_id == campaign.id, CampaignMessage.message_type == "invitation"
        )
    )
    offers = await session.scalars(
        select(CampaignOffer).where(CampaignOffer.campaign_id == campaign.id).order_by(CampaignOffer.offer_type)
    )
    registered = await _count(session, campaign.id)
    # Conditions are stored in English, as the reviewer saw them.
    telugu = {text: rules.conditions_te[key] for key, text in offer_rules.conditions.items()}
    return schemas.JoinPage(
        about=schemas.InTwoLanguages.model_validate(rules.about),
        invitation={m.language: m.message_body for m in messages},
        offers=[
            schemas.JoinOffer(
                offer_type=o.offer_type,
                name=schemas.InTwoLanguages(en=offer_rules.offer_name(o.offer_type), te=rules.offers_te[o.offer_type]),
                description=o.offer_description,
                conditions=[schemas.InTwoLanguages(en=c, te=telugu.get(c, c)) for c in o.eligibility_conditions],
                limited_to=o.target_participants,
                still_open=registered < o.target_participants,
            )
            for o in offers
        ],
        state=area.state,
        districts=area.districts,
        services=[
            schemas.ServiceOption(key=key, name=schemas.InTwoLanguages.model_validate(name))
            for key, name in rules.services.items()
        ],
        privacy=schemas.NoticeInTwoLanguages.model_validate(rules.privacy),
        consent=schemas.InTwoLanguages.model_validate(rules.consent),
        consent_version=rules.consent_version,
    )


async def _count(session: AsyncSession, campaign_id: UUID) -> int:
    found = await session.scalar(
        select(func.count()).select_from(Registration).where(Registration.campaign_id == campaign_id)
    )
    return found or 0


async def register(session: AsyncSession, token: str, body: schemas.RegistrationCreate) -> schemas.Registered:
    campaign, rules, area = await _open_campaign(session, token), registration_rules(), geography()
    if body.consent_version != rules.consent_version:
        raise AppError(409, "consent_outdated", "The privacy notice has changed. Reload the page and read it again.")
    district = area.district_of(body.district)
    if district is None or body.state.lower() != area.state.lower():
        raise AppError(422, "outside_area", coverage_message([body.district if district is None else body.state]))
    _require_names_only(body.full_name, body.display_name, body.business_name)
    services = list(dict.fromkeys(body.services))
    registration_id = await session.scalar(
        insert(Registration)
        .values(
            id=uuid4(),
            campaign_id=campaign.id,
            submission_id=body.submission_id,
            full_name=_one_line(body.full_name),
            display_name=_one_line(body.display_name),
            business_name=_one_line(body.business_name) if body.business_name else None,
            member_type=body.member_type,
            district=district,
            state=area.state,
            years_experience=body.years_experience,
            solar_experience=body.solar_experience,
            services=services,
            consent_given=body.consent_given,
            consent_version=body.consent_version,
        )
        .on_conflict_do_nothing(index_elements=["submission_id"])
        .returning(Registration.id)
    )
    if registration_id is None:
        return await _registered_before(session, campaign.id, body.submission_id)
    # Points and the outcome belong to the registration: all of it is saved, or nothing.
    earned = rules.points_for(solar_experience=body.solar_experience, services=len(services))
    session.add_all(
        LeaderboardPoint(registration_id=registration_id, points=points, reason=reason)
        for reason, points in earned.items()
    )
    session.add(CampaignEvent(campaign_id=campaign.id, event_type="joined", registration_id=registration_id))
    await session.flush()
    return schemas.Registered(
        display_name=_one_line(body.display_name),
        points=[schemas.PointsEarned(reason=reason, points=points) for reason, points in earned.items()],
    )


async def _registered_before(session: AsyncSession, campaign_id: UUID, submission_id: UUID) -> schemas.Registered:
    """The same form sent twice gets the same answer."""
    earlier = await session.scalar(
        select(Registration).where(Registration.submission_id == submission_id, Registration.campaign_id == campaign_id)
    )
    if earlier is None:
        raise AppError(409, "submission_used", "Reload the page and send the form again.")
    points = await session.scalars(
        select(LeaderboardPoint)
        .where(LeaderboardPoint.registration_id == earlier.id)
        .order_by(LeaderboardPoint.points.desc())
    )
    return schemas.Registered(
        display_name=earlier.display_name,
        points=[schemas.PointsEarned(reason=p.reason, points=p.points) for p in points],
    )


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _require_names_only(*texts: str | None) -> None:
    """People do type a phone number or an ID into a name field. A name on its own is fine here."""
    found = {kind for t in texts if t for kind in redact_text(t)[1]}
    if found - {"person_name"}:
        raise AppError(422, "contact_info_rejected", "Leave out phone numbers, email addresses and ID numbers.")


async def list_registrations(
    session: AsyncSession, campaign_id: UUID, *, offset: int, limit: int
) -> tuple[list[schemas.RegistrationListItem], int]:
    if await session.get(Campaign, campaign_id) is None:
        raise not_found("Campaign")
    points = (
        select(func.coalesce(func.sum(LeaderboardPoint.points), 0))
        .where(LeaderboardPoint.registration_id == Registration.id)
        .correlate(Registration)
        .scalar_subquery()
    )
    rows = await session.execute(
        select(Registration, points)
        .where(Registration.campaign_id == campaign_id)
        .order_by(Registration.registered_at.desc())
        .offset(offset)
        .limit(limit)
    )
    items = [
        schemas.RegistrationListItem(
            **{f: getattr(r, f) for f in schemas.RegistrationListItem.model_fields if f != "points"}, points=total
        )
        for r, total in rows
    ]
    return items, await _count(session, campaign_id)


async def delete_registration(session: AsyncSession, campaign_id: UUID, registration_id: UUID) -> None:
    deleted = await session.scalar(
        delete(Registration)
        .where(Registration.id == registration_id, Registration.campaign_id == campaign_id)
        .returning(Registration.id)
    )
    if deleted is None:
        raise not_found("Registration")
    # Only the ID: a log entry must not keep what was just deleted.
    logger.info("registration %s of campaign %s deleted on request", registration_id, campaign_id)
