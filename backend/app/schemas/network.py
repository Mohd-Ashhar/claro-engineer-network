"""Registration, leaderboard, outcomes and learning."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints

from app.graph.contracts import OfferType, SegmentKey
from app.schemas.campaigns import CampaignStatus
from app.schemas.common import ApiModel, RequestModel
from app.services.registration_rules import Confidence, PointReason, Service

MemberType = Literal["engineer", "contractor", "agency"]
EventType = Literal["opened", "joined", "ignored"]


class InTwoLanguages(ApiModel):
    en: str
    te: str


class NoticeInTwoLanguages(ApiModel):
    en: list[str]
    te: list[str]


class ServiceOption(ApiModel):
    key: Service
    name: InTwoLanguages


class JoinOffer(ApiModel):
    offer_type: OfferType
    name: InTwoLanguages
    # As the reviewer approved it. There is no Telugu version of this sentence.
    description: str
    conditions: list[InTwoLanguages]
    limited_to: int
    # False once as many engineers have registered as the offer was planned for.
    still_open: bool


class JoinPage(ApiModel):
    """What an invited person sees. Holds nothing about the research or the businesses found."""

    about: InTwoLanguages
    # As approved. A language the campaign was not written in is missing.
    invitation: dict[Literal["en", "te"], str]
    offers: list[JoinOffer]
    state: str
    districts: list[str]
    services: list[ServiceOption]
    privacy: NoticeInTwoLanguages
    consent: InTwoLanguages
    consent_version: str


class RegistrationCreate(RequestModel):
    # Made by the form, so that a double tap creates one registration.
    submission_id: UUID
    full_name: Annotated[str, StringConstraints(min_length=2, max_length=120)]
    # Shown on the leaderboard in place of the full name.
    display_name: Annotated[str, StringConstraints(min_length=2, max_length=40)]
    business_name: Annotated[str, StringConstraints(max_length=160)] | None = None
    member_type: MemberType
    district: Annotated[str, StringConstraints(min_length=2, max_length=60)]
    state: Annotated[str, StringConstraints(min_length=2, max_length=60)]
    years_experience: Annotated[int, Field(ge=0, le=60)]
    solar_experience: bool
    services: Annotated[list[Service], Field(max_length=10)] = []
    consent_given: Literal[True]
    consent_version: Annotated[str, StringConstraints(max_length=20)]


class PointsEarned(ApiModel):
    reason: PointReason
    points: int


class Registered(ApiModel):
    display_name: str
    points: list[PointsEarned]


class RegistrationListItem(ApiModel):
    """Personal details. Only for the people who run the campaigns."""

    id: UUID
    full_name: str
    display_name: str
    business_name: str | None
    member_type: MemberType
    district: str
    years_experience: int
    solar_experience: bool
    services: list[str]
    points: int
    consent_version: str
    registered_at: datetime


class LeaderboardRow(ApiModel):
    """Public. Only what the person agreed to show."""

    rank: int
    display_name: str
    district: str
    state: str
    points: int
    # The offers of the campaign that the person joined.
    benefits: list[str]


class EventCreate(RequestModel):
    """What a tester did, as the tester told us. Nothing here is tracked automatically."""

    tester_identifier: Annotated[str, StringConstraints(pattern=r"^T[0-9]{2,4}$")]
    event_type: EventType
    tester_consented: Literal[True]
    # The offer that mattered most to the tester, and what they said about it.
    offer_type: OfferType | None = None
    comment: Annotated[str, StringConstraints(max_length=300)] | None = None


class CampaignEvent(ApiModel):
    id: UUID
    tester_identifier: str
    event_type: EventType
    offer_type: OfferType | None
    comment: str | None
    created_at: datetime


class Response(ApiModel):
    """Outcomes reported by testers. Registrations are counted on their own, since nobody knows who saw the link."""

    # Different people. The confidence follows from this number.
    testers: int
    # One for each tester and campaign. The same as testers for a single campaign.
    tests: int
    opened: int
    joined: int
    ignored: int
    # Percent of the tests that ended with joining. Empty without testers.
    join_rate: int | None
    confidence: Confidence | None
    registrations: int


class OfferResponse(ApiModel):
    offer_type: OfferType
    name: str
    campaigns: int
    # In the campaigns that contain this offer.
    tests: int
    joined: int
    join_rate: int | None
    # Testers who said that this offer mattered most to them.
    named_most_important: int


class CampaignResponse(ApiModel):
    campaign_id: UUID
    campaign_name: str
    segment_key: SegmentKey
    segment_name: str
    status: CampaignStatus
    response: Response


class SegmentResponse(ApiModel):
    segment_key: SegmentKey
    segment_name: str
    campaigns: int
    response: Response


class AnalyticsOverview(ApiModel):
    total: Response
    campaigns: list[CampaignResponse]
    segments: list[SegmentResponse]
    offers: list[OfferResponse]


class CampaignAnalytics(ApiModel):
    campaign_id: UUID
    campaign_name: str
    # Outcomes can be recorded only for a campaign that has been approved.
    can_record: bool
    response: Response
    offers: list[OfferResponse]
    events: list[CampaignEvent]


class Recommendation(ApiModel):
    id: UUID
    recommendation: str
    # What the model saw in the outcomes, and the figures it rests on. Code copies the figures from the database.
    observation: str
    figures: dict[str, int]
    sample_size: int
    confidence_level: Confidence
    created_at: datetime


class Recommendations(ApiModel):
    items: list[Recommendation]
    analysis: Literal["idle", "running", "failed"]
    error: str | None
    # Outcomes have been recorded since the last analysis.
    new_outcomes: bool
