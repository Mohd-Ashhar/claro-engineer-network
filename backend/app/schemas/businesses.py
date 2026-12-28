from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import StringConstraints

from app.schemas.common import ApiModel, RequestModel

AreaMatch = Literal["based_in", "serves"]
VerificationStatus = Literal["unverified", "verified", "partially_verified", "needs_review", "insufficient_evidence"]
BusinessSort = Literal["trust_score", "fit_score", "name", "sources", "newest"]


class BusinessListItem(ApiModel):
    id: UUID
    name: str
    business_type: str
    town: str | None
    district: str | None
    area_match: AreaMatch
    website_url: str | None
    evidence_trust_score: Decimal | None
    partnership_fit_score: Decimal | None
    verification_status: VerificationStatus
    sources: int
    possible_duplicate: bool
    last_verified_at: datetime | None


class Location(ApiModel):
    location_type: str
    town: str | None
    district: str | None
    state: str | None
    pin_code: str | None


class Identifier(ApiModel):
    issuer: str
    identifier_type: str
    value: str


class SeenInRun(ApiModel):
    run_id: UUID
    goal: str
    discovered_via: str
    is_new: bool
    # Why this run checked the business in depth, if it did.
    selection_reason: str | None
    evidence_checked_at: datetime | None
    created_at: datetime


class Note(ApiModel):
    id: UUID
    author: str
    note: str
    created_at: datetime


class NoteCreate(RequestModel):
    note: Annotated[str, StringConstraints(min_length=1, max_length=2000)]


class ScoreLine(ApiModel):
    """The points for one dimension, why they were given and which evidence they rest on."""

    dimension: str
    points: int
    maximum: int
    band: str
    reason: str
    basis: Literal["evidenced", "unknown", "negative"]
    evidence_ids: list[UUID]


class Mismatch(ApiModel):
    kind: str
    material: bool
    description: str
    evidence_ids: list[UUID]


class Verification(ApiModel):
    """The result of one run's in-depth check."""

    id: UUID
    run_id: UUID
    goal: str
    status: VerificationStatus
    status_reason: str
    evidence_trust_score: Decimal
    partnership_fit_score: Decimal
    trust_breakdown: list[ScoreLine]
    fit_breakdown: list[ScoreLine]
    summary: str | None
    mismatches: list[Mismatch]
    missing_evidence: list[str]
    recommendation: str | None
    scoring_version: str
    verified_at: datetime


class BusinessDetail(BusinessListItem):
    state: str | None
    services: list[str]
    locations: list[Location]
    identifiers: list[Identifier]
    # Other names this business was found under before the records were joined.
    merged_names: list[str]
    runs: list[SeenInRun]
    notes: list[Note]
    created_at: datetime


class Evidence(ApiModel):
    id: UUID
    claim_type: str
    claim_value: dict[str, Any]
    excerpt: str
    status: str
    source_name: str
    source_type: str
    source_url: str
    access_mode: str
    # Three separate judgments, each with its reason. They are never combined.
    authenticity: str
    authenticity_basis: str
    grounding: str
    grounding_basis: str
    freshness: str
    evidence_date: date | None
    date_basis: str
    retrieved_at: datetime


class DuplicateSide(ApiModel):
    id: UUID
    name: str
    town: str | None
    district: str | None
    website_url: str | None
    source_names: list[str]


class DuplicatePair(ApiModel):
    id: UUID
    rule: str
    name_similarity: Decimal
    signals: dict[str, Any]
    left: DuplicateSide
    right: DuplicateSide


class DuplicateDecision(RequestModel):
    same_business: bool


class Source(ApiModel):
    id: UUID
    source_name: str
    source_type: str
    source_url: str
    title: str
    access_mode: str
    extraction_status: str
    note: str | None
    published_at: datetime | None
    retrieved_at: datetime
