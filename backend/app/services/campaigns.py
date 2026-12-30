"""Campaigns: what they contain, whether they may go forward, and how people change them."""

from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import asdict, dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import AppError, not_found, require_no_contact_details
from app.graph.contracts import CampaignDraft, Language, MessageDraft, OfferType
from app.models import (
    AcquisitionGoal,
    BudgetPool,
    BusinessSegment,
    Campaign,
    CampaignMessage,
    CampaignOffer,
    ResearchRun,
)
from app.schemas.campaigns import CampaignProblem, CampaignUpdate, OfferCheck, OfferCheckRequest, OfferInput
from app.services.budget import Terms, check_offers, combined_reward, required_budget, rupees
from app.services.campaign_rules import Problem, campaign_rules
from app.services.offer_mix import check_mix
from app.services.redaction import clean
from app.services.retention import require_open
from app.services.wording import (
    LANGUAGE_NAMES,
    check_amounts,
    check_message,
    check_statements,
    free_link,
    tidy,
    with_note,
    with_opt_out,
)

EDITABLE = ("draft", "pending_approval", "needs_revision")
# The model's offers broke a limit and were not saved. Goes away once a person adds offers.
_REFUSED = "offers_refused"


@dataclass(frozen=True)
class Offer(Terms):
    description: str
    conditions: tuple[str, ...]


@dataclass(frozen=True)
class Message:
    body: str
    follow_up: str
    invitation: str


@dataclass(frozen=True)
class Content:
    """Everything a campaign says and offers."""

    name: str
    angle: str
    value_proposition: str
    target_audience: str
    objective: str
    rationale: str
    offers: tuple[Offer, ...]
    messages: Mapping[Language, Message]


def from_draft(draft: CampaignDraft) -> Content:
    """The model's draft in the form in which it is stored: tidied, with the standard sentences added."""

    def text(value: str) -> str:
        return free_link(tidy(clean(value)))

    def message(language: Language, written: MessageDraft) -> Message:
        first, invitation, follow_up = (text(t) for t in (written.first_message, written.invitation, written.follow_up))
        return Message(
            body=with_opt_out(with_note(first, language), language) if first else "",
            follow_up=with_opt_out(follow_up, language) if follow_up else "",
            invitation=with_note(invitation, language) if invitation else "",
        )

    written: list[tuple[Language, MessageDraft | None]] = [("en", draft.english), ("te", draft.telugu)]
    conditions = campaign_rules().conditions
    return Content(
        name=text(draft.campaign_name),
        angle=text(draft.angle),
        value_proposition=text(draft.value_proposition),
        target_audience=text(draft.target_audience),
        objective=text(draft.objective),
        rationale=f"{text(draft.why_this_group)}\n\n{text(draft.why_these_offers)}",
        offers=tuple(
            Offer(
                o.offer_type,
                Decimal(o.reward_per_engineer),
                o.target_participants,
                text(o.description),
                tuple(conditions[c] for c in dict.fromkeys(o.conditions)),
            )
            for o in draft.offers
        ),
        messages={language: message(language, m) for language, m in written if m is not None},
    )


def all_texts(content: Content) -> list[str]:
    """Everything a person will read in it."""
    messages = [t for m in content.messages.values() for t in (m.body, m.follow_up, m.invitation)]
    own = [content.name, content.angle, content.value_proposition, content.target_audience, content.objective]
    return [*own, content.rationale, *(o.description for o in content.offers), *messages]


# --- Checks -------------------------------------------------------------------


def check(content: Content, languages: Collection[str], available: Decimal) -> list[Problem]:
    """Every reason why this campaign may not go forward."""
    return [*check_offers(content.offers, available), *check_texts(content, languages)]


def check_texts(content: Content, languages: Collection[str]) -> list[Problem]:
    rules = campaign_rules()
    cash = {o.reward for o in content.offers if (r := rules.offers.get(o.offer_type)) and r.cash}
    problems = []
    parts = {
        "campaign name": content.name,
        "angle": content.angle,
        "value proposition": content.value_proposition,
        **{f"description of an offer ({o.offer_type.replace('_', ' ')})": o.description for o in content.offers},
    }
    for part, text in parts.items():
        if not text:
            problems.append(Problem("text_missing", f"The {part} is empty."))
        for p in [*check_statements([text]), *check_amounts(text, cash)]:
            problems.append(Problem(p.code, f"The {part}: {p.message[0].lower() + p.message[1:]}"))
    for language in rules.standard_note:
        message = content.messages.get(language)
        if message is None:
            if language in languages:
                problems.append(Problem("message_missing", f"The {LANGUAGE_NAMES[language]} message is missing."))
            continue
        problems += check_message(
            language,
            body=message.body,
            follow_up=message.follow_up,
            is_invitation=False,
            allowed=cash,
        )
        problems += check_message(language, body=message.invitation, follow_up=None, is_invitation=True, allowed=cash)
    return problems


async def uncommitted_budget(session: AsyncSession) -> Decimal:
    pool = (await session.scalars(select(BudgetPool).where(BudgetPool.name == "global"))).one()
    return pool.total_limit - pool.committed_amount


async def review(session: AsyncSession, campaign: Campaign, available: Decimal) -> list[Problem]:
    """Check the campaign as it is stored now, and keep the result with it."""
    languages = await session.scalar(
        select(AcquisitionGoal.target_languages)
        .join(ResearchRun, ResearchRun.goal_id == AcquisitionGoal.id)
        .where(ResearchRun.id == campaign.research_run_id)
    )
    content = await load_content(session, campaign)
    problems = check(content, languages or [], available)
    if not content.offers and (refused := [p for p in campaign.problems if p["code"] == _REFUSED]):
        problems = [Problem(**refused[0]), *(p for p in problems if p.code != "offer_missing")]
    campaign.problems = [asdict(p) for p in problems]
    campaign.proposed_budget = required_budget(content.offers)
    await session.flush()
    return problems


# --- Storing ------------------------------------------------------------------


async def load_content(session: AsyncSession, campaign: Campaign) -> Content:
    offers = await session.scalars(
        select(CampaignOffer).where(CampaignOffer.campaign_id == campaign.id).order_by(CampaignOffer.offer_type)
    )
    parts: dict[tuple[str, str], CampaignMessage] = {
        (m.language, m.message_type): m
        for m in await session.scalars(select(CampaignMessage).where(CampaignMessage.campaign_id == campaign.id))
    }
    messages: dict[Language, Message] = {}
    for language in campaign_rules().standard_note:
        first, invitation = parts.get((language, "initial_outreach")), parts.get((language, "invitation"))
        if first or invitation:
            messages[language] = Message(
                body=first.message_body if first else "",
                follow_up=(first and first.follow_up_body) or "",
                invitation=invitation.message_body if invitation else "",
            )
    return Content(
        name=campaign.campaign_name,
        angle=campaign.campaign_angle,
        value_proposition=campaign.value_proposition,
        target_audience=campaign.target_audience,
        objective=campaign.campaign_objective,
        rationale=campaign.rationale,
        offers=tuple(
            Offer(
                o.offer_type,
                o.reward_per_engineer,
                o.target_participants,
                o.offer_description,
                tuple(o.eligibility_conditions),
            )
            for o in offers
        ),
        messages=messages,
    )


async def create(
    session: AsyncSession,
    run_id: UUID,
    segment_id: UUID,
    content: Content,
    available: Decimal,
    planned: Sequence[OfferType],
) -> UUID | None:
    """Save the model's campaign as a draft. Offers that break a rule or were not planned are described, never saved.

    Returns None if this group already has a campaign.
    """
    rules = campaign_rules()
    wrong_offers = [
        *check_offers(content.offers, available),
        *check_mix([o.offer_type for o in content.offers], planned),
    ]
    problems = []
    if wrong_offers and content.offers:
        proposed = "; ".join(
            f"{rules.offer_name(o.offer_type)}, {rupees(o.reward)} for each of {o.participants} engineers"
            for o in content.offers
        )
        reasons = " ".join(p.message for p in wrong_offers)
        problems = [Problem(_REFUSED, f"The offers the model proposed were refused ({proposed}). {reasons}")]
    campaign_id = await session.scalar(
        insert(Campaign)
        .values(
            research_run_id=run_id,
            segment_id=segment_id,
            campaign_name=content.name,
            campaign_angle=content.angle,
            value_proposition=content.value_proposition,
            target_audience=content.target_audience,
            campaign_objective=content.objective,
            rationale=content.rationale,
            problems=[asdict(p) for p in problems],
        )
        .on_conflict_do_nothing()
        .returning(Campaign.id)
    )
    if campaign_id is None:
        return None
    for language, message in content.messages.items():
        session.add(
            CampaignMessage(
                campaign_id=campaign_id,
                language=language,
                message_type="initial_outreach",
                message_body=message.body,
                follow_up_body=message.follow_up,
            )
        )
        session.add(
            CampaignMessage(
                campaign_id=campaign_id, language=language, message_type="invitation", message_body=message.invitation
            )
        )
    if not wrong_offers:
        _add_offers(session, campaign_id, content.offers)
    await session.flush()
    return campaign_id


def _add_offers(session: AsyncSession, campaign_id: UUID, offers: Sequence[Offer]) -> None:
    for o in offers:
        session.add(
            CampaignOffer(
                campaign_id=campaign_id,
                offer_type=o.offer_type,
                offer_description=o.description,
                reward_per_engineer=o.reward,
                target_participants=o.participants,
                total_allocated_budget=o.total,
                eligibility_conditions=list(o.conditions),
            )
        )


async def finish_drafts(session: AsyncSession, run_id: UUID) -> dict[str, Any]:
    """Check every draft of a run from what is stored, and queue the sound ones for approval.

    The campaigns of one run have to fit into the free budget together.
    """
    campaigns = await session.scalars(
        select(Campaign)
        .join(BusinessSegment, BusinessSegment.id == Campaign.segment_id)
        .where(Campaign.research_run_id == run_id)
        .order_by(BusinessSegment.segment_key)
        .with_for_update(of=Campaign)
    )
    available = await uncommitted_budget(session)
    counts: Counter[str] = Counter()
    proposed = Decimal(0)
    for campaign in campaigns.all():
        if campaign.campaign_status == "draft" and not await review(session, campaign, available - proposed):
            campaign.campaign_status = "pending_approval"
            await session.flush()
        counts["campaigns"] += 1
        counts["awaiting_approval"] += campaign.campaign_status == "pending_approval"
        counts["with_open_problems"] += bool(campaign.problems)
        proposed += campaign.proposed_budget
    return {**counts, "proposed_budget": str(proposed)}


# --- Changes by people --------------------------------------------------------


async def _locked(session: AsyncSession, campaign_id: UUID, version: int) -> Campaign:
    campaign = await session.get(Campaign, campaign_id, with_for_update=True)
    if campaign is None:
        raise not_found("Campaign")
    if campaign.campaign_status not in EDITABLE:
        raise AppError(409, "campaign_locked", "A campaign cannot change after it has been decided.")
    if campaign.version != version:
        raise AppError(409, "stale_version", "The campaign changed after you opened it. Review the latest version.")
    return campaign


async def update(session: AsyncSession, campaign_id: UUID, body: CampaignUpdate) -> None:
    """Save a person's changes. Money limits are never bent; problems with the wording are saved and shown."""
    campaign = await _locked(session, campaign_id, body.version)
    changes = body.model_dump(include=set(_TEXTS), exclude_none=True)
    messages, offers = body.messages or [], body.offers
    require_no_contact_details(
        *changes.values(),
        *(text for m in messages for text in (m.message_body, m.follow_up_body)),
        *(text for o in offers or [] for text in (o.offer_description, *o.eligibility_conditions)),
    )
    available = await uncommitted_budget(session)
    for name, text in changes.items():
        setattr(campaign, name, tidy(text))
    if offers is not None:
        wanted = [_offer(o) for o in offers]
        if problems := check_offers(wanted, available):
            details = [asdict(p) for p in problems]
            raise AppError(422, "offers_invalid", " ".join(p.message for p in problems), details)
        await session.execute(delete(CampaignOffer).where(CampaignOffer.campaign_id == campaign_id))
        _add_offers(session, campaign_id, wanted)
    for m in messages:
        values = {
            "message_body": tidy(m.message_body),
            "follow_up_body": tidy(m.follow_up_body) if m.follow_up_body else None,
            "generated_by_ai": False,
        }
        await session.execute(
            insert(CampaignMessage)
            .values(campaign_id=campaign_id, language=m.language, message_type=m.message_type, **values)
            .on_conflict_do_update(
                index_elements=[CampaignMessage.campaign_id, CampaignMessage.language, CampaignMessage.message_type],
                set_=values,
            )
        )
    campaign.version += 1
    await session.flush()
    await review(session, campaign, available)


_TEXTS = ("campaign_name", "campaign_angle", "value_proposition", "target_audience", "campaign_objective")


def _offer(o: OfferInput) -> Offer:
    return Offer(
        o.offer_type,
        o.reward_per_engineer,
        o.target_participants,
        tidy(o.offer_description),
        tuple(o.eligibility_conditions),
    )


async def submit(session: AsyncSession, campaign_id: UUID, version: int) -> None:
    """Queue a campaign for approval. It has to pass every check at this moment."""
    campaign = await _locked(session, campaign_id, version)
    if campaign.campaign_status == "pending_approval":
        raise AppError(409, "invalid_transition", "This campaign is already waiting for approval.")
    await require_open(session, campaign.research_run_id)
    if problems := await review(session, campaign, await uncommitted_budget(session)):
        details = [asdict(p) for p in problems]
        raise AppError(409, "campaign_has_problems", "Solve the open problems of this campaign first.", details)
    campaign.campaign_status = "pending_approval"
    await session.flush()


async def set_registration_open(session: AsyncSession, campaign_id: UUID, *, is_open: bool) -> None:
    """Close the registration page of an approved campaign for a while, or open it again. The approval stands."""
    campaign = await session.get(Campaign, campaign_id, with_for_update=True)
    if campaign is None:
        raise not_found("Campaign")
    current, wanted = ("paused", "approved") if is_open else ("approved", "paused")
    if campaign.campaign_status != current:
        problem = "is not closed" if is_open else "is not open"
        raise AppError(409, "invalid_transition", f"The registration page of this campaign {problem}.")
    campaign.campaign_status = wanted
    await session.flush()


async def validate_offers(session: AsyncSession, campaign_id: UUID, body: OfferCheckRequest) -> OfferCheck:
    """What the figures would cost and whether they are allowed. Nothing is saved."""
    campaign = await session.get(Campaign, campaign_id)
    if campaign is None:
        raise not_found("Campaign")
    others: Sequence[Terms]
    if body.other_offers is None:
        stored = (await load_content(session, campaign)).offers
        others = [o for o in stored if o.offer_type != body.offer_type]
    else:
        others = [Terms(o.offer_type, o.reward_per_engineer, o.target_participants) for o in body.other_offers]
    offers = [Terms(body.offer_type, body.reward_per_engineer, body.target_participants), *others]
    # What an approved campaign has committed is still its own.
    available = await uncommitted_budget(session) + campaign.committed_budget
    problems = check_offers(offers, available)
    required = required_budget(offers)
    return OfferCheck(
        valid=not problems,
        required_budget=required,
        remaining_budget=available - required,
        reward_per_engineer=combined_reward(offers),
        problems=[CampaignProblem.model_validate(p) for p in problems],
    )
