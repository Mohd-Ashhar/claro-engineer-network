from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints

from app.graph.contracts import Language, OfferType, SegmentKey
from app.schemas.businesses import AreaMatch, VerificationStatus
from app.schemas.common import ApiModel, RequestModel

CampaignStatus = Literal["draft", "pending_approval", "needs_revision", "approved", "rejected", "paused", "completed"]
# The first message carries its follow-up. The invitation is shown on the registration page.
MessageType = Literal["initial_outreach", "invitation"]
ShortText = Annotated[str, StringConstraints(min_length=1, max_length=200)]
LongText = Annotated[str, StringConstraints(min_length=1, max_length=1000)]
# Wide enough to accept a wrong figure and answer with the reason.
Amount = Annotated[Decimal, Field(ge=0, le=1_000_000, decimal_places=2)]
People = Annotated[int, Field(ge=0, le=1_000_000)]


class CampaignProblem(ApiModel):
    code: str
    message: str


class CampaignListItem(ApiModel):
    id: UUID
    run_id: UUID
    campaign_name: str
    segment_key: SegmentKey
    segment_name: str
    # Businesses in the group, not engineers.
    audience_size: int
    status: CampaignStatus
    version: int
    open_problems: int
    proposed_budget: Decimal
    committed_budget: Decimal
    created_at: datetime
    updated_at: datetime


class AudienceMember(ApiModel):
    business_id: UUID
    name: str
    town: str | None
    area_match: AreaMatch
    evidence_trust_score: Decimal
    partnership_fit_score: Decimal
    verification_status: VerificationStatus
    # From the score: what the sources say it does, and where.
    fit_reason: str
    # False if a later decision, for example about a duplicate, changed its result.
    still_qualifies: bool


class CampaignMessage(ApiModel):
    language: Language
    message_type: MessageType
    subject: str | None
    message_body: str
    follow_up_body: str | None
    generated_by_ai: bool
    updated_at: datetime


class CampaignOffer(ApiModel):
    offer_type: OfferType
    name: str
    paid_in_cash: bool
    offer_description: str
    reward_per_engineer: Decimal
    target_participants: int
    total_allocated_budget: Decimal
    eligibility_conditions: list[str]


class CampaignBudget(ApiModel):
    """This campaign against both limits. Worked out by the server from the stored offers."""

    required: Decimal
    reward_per_engineer: Decimal
    reward_limit: Decimal
    total_limit: Decimal
    # Already committed to approved campaigns.
    committed: Decimal
    # Free before and after this campaign.
    remaining: Decimal
    remaining_after: Decimal
    # Other campaigns that wait for approval. They may not all fit.
    others_awaiting: Decimal


class OfferOption(ApiModel):
    """What an operator can choose from."""

    offer_type: OfferType
    name: str
    what: str
    paid_in_cash: bool
    enabled: bool


class Decision(ApiModel):
    """One entry of the approval history."""

    action: Literal["approved", "rejected", "requested_revision"]
    comments: str | None
    campaign_version: int
    reviewer: str
    created_at: datetime


class RegistrationLink(ApiModel):
    url: str
    activated_at: datetime
    registrations: int


class CampaignDetail(CampaignListItem):
    goal: str
    segment_description: str
    campaign_angle: str
    value_proposition: str
    target_audience: str
    campaign_objective: str
    rationale: str
    can_change: bool
    problems: list[CampaignProblem]
    audience: list[AudienceMember]
    messages: list[CampaignMessage]
    offers: list[CampaignOffer]
    budget: CampaignBudget
    offer_options: list[OfferOption]
    conditions: list[str]
    decisions: list[Decision]
    # Empty until a person has approved the campaign and the workflow has opened its page.
    registration_link: RegistrationLink | None
    # Set once the businesses and registrations behind this campaign have been deleted.
    data_deleted_at: datetime | None


class MessageInput(RequestModel):
    language: Language
    message_type: MessageType
    subject: Annotated[str, StringConstraints(max_length=300)] | None = None
    message_body: Annotated[str, StringConstraints(max_length=3000)]
    follow_up_body: Annotated[str, StringConstraints(max_length=3000)] | None = None


class OfferFigures(RequestModel):
    offer_type: OfferType
    reward_per_engineer: Amount
    target_participants: People


class OfferInput(OfferFigures):
    offer_description: Annotated[str, StringConstraints(min_length=1, max_length=500)]
    eligibility_conditions: Annotated[list[ShortText], Field(max_length=10)] = []


class CampaignUpdate(RequestModel):
    """Only what is sent changes. Offers are replaced as a whole, since their limits apply together."""

    version: int
    campaign_name: ShortText | None = None
    campaign_angle: LongText | None = None
    value_proposition: LongText | None = None
    target_audience: LongText | None = None
    campaign_objective: LongText | None = None
    messages: Annotated[list[MessageInput], Field(max_length=4)] | None = None
    offers: Annotated[list[OfferInput], Field(max_length=5)] | None = None


class CampaignVersion(RequestModel):
    """The version the person is looking at."""

    version: int


class Approve(CampaignVersion):
    comments: Annotated[str, StringConstraints(max_length=1000)] | None = None


class TurnDown(CampaignVersion):
    """A rejection or a request for changes. The operator has to learn the reason."""

    comments: Annotated[str, StringConstraints(min_length=3, max_length=1000)]


class OfferCheckRequest(RequestModel):
    """Checks figures without saving them, together with the campaign's other offers."""

    reward_per_engineer: Amount
    target_participants: People
    offer_type: OfferType = "joining_kit"
    # As they stand in the form. The stored ones are used if this is left out.
    other_offers: Annotated[list[OfferFigures], Field(max_length=5)] | None = None


class OfferCheck(ApiModel):
    valid: bool
    required_budget: Decimal
    remaining_budget: Decimal
    reward_per_engineer: Decimal
    problems: list[CampaignProblem]
