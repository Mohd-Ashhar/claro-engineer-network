"""Structured data passed between the model, the workflow and the API."""

from datetime import datetime
from typing import Literal, get_args
from uuid import UUID

from pydantic import BaseModel, Field

BusinessCategory = Literal[
    "solar_epc",
    "solar_contractor",
    "installation_agency",
    "maintenance_agency",
    "equipment_installer",
    "engineering_firm",
]
QueryCategory = Literal[
    "solar_epc",
    "solar_installer",
    "solar_maintenance",
    "equipment_installer",
    "government_empanelled",
    "business_directory",
]
Language = Literal["en", "te"]
BUSINESS_CATEGORIES: tuple[str, ...] = get_args(BusinessCategory)
QUERY_CATEGORIES: tuple[str, ...] = get_args(QueryCategory)
MIN_QUERIES, MAX_QUERIES = 6, 20


class ParsedGoal(BaseModel):
    """What the model reads in the goal. Checked against the text before use."""

    is_partner_search: bool
    places_named: list[str]
    target_count: int | None
    categories: list[BusinessCategory]
    requirements: list[str]


class PlannedQuery(BaseModel):
    query: str
    category: QueryCategory
    reason: str = ""


class QueryDraft(BaseModel):
    queries: list[PlannedQuery]


class ConfirmedGoal(BaseModel):
    """The goal after the backend has checked it. Shown to the operator."""

    target_count: int
    discovery_target: int
    districts: list[str]
    state: str
    categories: list[BusinessCategory]
    languages: list[Language]
    requirements: list[str]
    notes: list[str] = Field(default_factory=list)


class SearchPlan(BaseModel):
    """Stored in research_runs.search_plan."""

    goal: ConfirmedGoal
    queries: list[PlannedQuery] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    edited: bool = False
    confirmed_at: datetime | None = None
    confirmed_by: UUID | None = None


# --- What the model reads on a page -------------------------------------------

BusinessType = Literal[
    "solar_epc", "solar_contractor", "installation_agency", "maintenance_provider", "independent_business", "unknown"
]
SolarService = Literal[
    "rooftop_installation",
    "ground_mounted_plants",
    "solar_pumps",
    "solar_water_heaters",
    "batteries_and_inverters",
    "maintenance_and_repair",
    "equipment_sales",
]


class PlaceOnPage(BaseModel):
    place: str
    relation: Literal["has_office", "serves"]
    excerpt: str


class BusinessOnPage(BaseModel):
    name: str
    owns_this_site: bool
    business_type: BusinessType
    services: list[SolarService]
    services_excerpt: str | None
    places: list[PlaceOnPage]


class PageReading(BaseModel):
    """What the model reads on a page. Every excerpt is checked against the page before use."""

    businesses: list[BusinessOnPage]


# --- What the model reads when it checks one business -------------------------

FindingKind = Literal["solar_services", "office", "service_area", "recent_work", "experience", "closed_or_barred"]


class SameBusiness(BaseModel):
    """A source the model takes to be about the business. Code checks whether that is proven."""

    source: int
    name_on_page: str


class Finding(BaseModel):
    source: int
    kind: FindingKind
    excerpt: str


class EvidenceReading(BaseModel):
    same_business: list[SameBusiness]
    findings: list[Finding]


class OpenPage(BaseModel):
    source: int


class SearchWeb(BaseModel):
    query: str


# --- What the model writes for one group of businesses ------------------------

OfferType = Literal["joining_kit", "training_support", "referral_bonus", "onboarding_assistance", "faster_payment"]
Condition = Literal["works_in_area", "solar_experience", "registration_confirmed", "one_per_engineer"]
SegmentKey = Literal["established_epc", "small_contractors", "independent_engineering"]


class GroupOffers(BaseModel):
    group: SegmentKey
    main_offer: OfferType
    second_offer: OfferType | None
    reason: str


class OfferPlan(BaseModel):
    """Which offers each group gets. Code makes sure that no two groups get the same main offer."""

    groups: list[GroupOffers]


class ProposedOffer(BaseModel):
    offer_type: OfferType
    description: str
    reward_per_engineer: int
    target_participants: int
    conditions: list[Condition]


class MessageDraft(BaseModel):
    first_message: str
    follow_up: str
    invitation: str


class CampaignDraft(BaseModel):
    """Checked by code before use. Wrong amounts, promises and missing parts are sent back once."""

    campaign_name: str
    angle: str
    value_proposition: str
    target_audience: str
    objective: str
    why_this_group: str
    why_these_offers: str
    offers: list[ProposedOffer]
    english: MessageDraft | None
    telugu: MessageDraft | None


# --- What the model concludes from the outcomes of a campaign -----------------


class LearningPoint(BaseModel):
    observation: str
    recommendation: str
    # Names of figures it was given. The app shows their values, so the texts contain none.
    based_on: list[str]


class LearningDraft(BaseModel):
    points: list[LearningPoint]
