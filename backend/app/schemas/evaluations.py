"""Cases in which a person checks the AI's work, their answers, and the report built from them."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator

from app.graph.contracts import Language
from app.schemas.businesses import ScoreLine, VerificationStatus
from app.schemas.common import ApiModel, RequestModel

Category = Literal["extraction", "deduplication", "verification", "trust_scoring", "campaign_quality"]
ExtractedField = Literal["name", "places", "services", "website", "source"]
FieldVerdict = Literal["correct", "wrong", "missing", "not_stated"]
PairDecision = Literal["merged", "flagged", "kept_apart"]
AssessedStatus = Literal["verified", "partially_verified", "needs_review", "insufficient_evidence"]
YesNo = Literal["yes", "no", "not_applicable"]
Rating = Annotated[int, Field(ge=1, le=5)]


# --- What the AI produced ---------------------------------------------------------


class Quote(ApiModel):
    claim: str
    excerpt: str
    source_name: str
    source_url: str
    # A search summary is not the page itself.
    access_mode: str


class JudgedQuote(Quote):
    authenticity: str
    grounding: str
    freshness: str
    evidence_date: date | None
    supports: bool


class ExtractionCase(ApiModel):
    category: Literal["extraction"] = "extraction"
    name: str
    places: list[str]
    services: list[str]
    website_url: str | None
    quotes: list[Quote]


class Record(ApiModel):
    name: str
    town: str | None
    district: str | None
    website_url: str | None
    quotes: list[Quote]


class DuplicateCase(ApiModel):
    category: Literal["deduplication"] = "deduplication"
    left: Record
    right: Record


class DuplicateAnswer(ApiModel):
    decision: PairDecision
    rule: str
    name_similarity: Decimal


class VerificationCase(ApiModel):
    category: Literal["verification"] = "verification"
    name: str
    quotes: list[JudgedQuote]
    summary: str | None
    # What the AI says does not add up, and what it says it could not find.
    mismatches: list[str]
    missing_evidence: list[str]


class TrustCase(ApiModel):
    category: Literal["trust_scoring"] = "trust_scoring"
    name: str
    quotes: list[JudgedQuote]
    mismatches: list[str]


class TrustAnswer(ApiModel):
    score: int
    status: VerificationStatus
    status_reason: str
    breakdown: list[ScoreLine]


class CampaignText(ApiModel):
    message_type: str
    # Only in cases drawn before messages took the form of WhatsApp messages.
    subject: str | None = None
    message_body: str
    follow_up_body: str | None


class OfferedTerms(ApiModel):
    name: str
    description: str
    reward_per_engineer: Decimal
    target_participants: int
    conditions: list[str]


class CampaignCase(ApiModel):
    category: Literal["campaign_quality"] = "campaign_quality"
    campaign_name: str
    segment_name: str
    segment_description: str
    audience_size: int
    language: Language
    texts: list[CampaignText]
    offers: list[OfferedTerms]


Content = Annotated[
    ExtractionCase | DuplicateCase | VerificationCase | TrustCase | CampaignCase, Field(discriminator="category")
]


class AiOutput(ApiModel):
    """Stored with the case, so that later changes to the records do not change what was judged."""

    shown: Content
    # Shown only after the person has answered, so that it cannot influence them.
    withheld: TrustAnswer | DuplicateAnswer | None = None


# --- What the person answers --------------------------------------------------------


class ExtractionAnswers(RequestModel):
    category: Literal["extraction"]
    name: FieldVerdict
    places: FieldVerdict
    services: FieldVerdict
    website: FieldVerdict
    source: FieldVerdict


class DuplicateAnswers(RequestModel):
    category: Literal["deduplication"]
    same_business: bool


class VerificationAnswers(RequestModel):
    category: Literal["verification"]
    quotes_support_claims: YesNo
    sources_independent: YesNo
    mismatches_right: YesNo
    uncertainty_right: YesNo


class TrustAnswers(RequestModel):
    category: Literal["trust_scoring"]
    score: Annotated[int, Field(ge=0, le=100)]
    status: AssessedStatus


class CampaignAnswers(RequestModel):
    category: Literal["campaign_quality"]
    fits_segment: Rating
    offers_suitable: Rating
    language_correct: Rating
    clear: Rating
    facts_correct: Rating
    claims_honest: Rating


Answers = Annotated[
    ExtractionAnswers | DuplicateAnswers | VerificationAnswers | TrustAnswers | CampaignAnswers,
    Field(discriminator="category"),
]


class Assess(RequestModel):
    # Leave the answers out if the case cannot be judged, and say why.
    answers: Answers | None
    notes: Annotated[str, StringConstraints(max_length=1000)] | None = None

    @model_validator(mode="after")
    def _say_why(self) -> "Assess":
        if self.answers is None and not self.notes:
            raise ValueError("Say why this case cannot be judged.")
        return self


class ConclusionInput(RequestModel):
    worst_mistake: Annotated[str, StringConstraints(min_length=10, max_length=1000)]
    corrective_action: Annotated[str, StringConstraints(min_length=10, max_length=1000)]


# --- What the screens show -----------------------------------------------------------


class SampleRequest(RequestModel):
    run_id: UUID


class SampleListItem(ApiModel):
    run_id: UUID
    goal: str
    cases: int
    assessed: int
    drawn_at: datetime


class CaseResult(ApiModel):
    # Empty if the case could not be judged.
    answers: Answers | None
    passed: bool | None
    notes: str | None
    assessed_by: str
    assessed_at: datetime


class EvaluationCase(ApiModel):
    id: UUID
    category: Category
    # Empty once the data of the run has been deleted.
    content: Content | None
    withheld: TrustAnswer | DuplicateAnswer | None
    # The answer is final, because the AI's own answer was shown after it.
    final: bool
    result: CaseResult | None


class Band(ApiModel):
    points: int
    meaning: str


class GuideLine(ApiModel):
    dimension: str
    bands: list[Band]


class TrustGuide(ApiModel):
    lines: list[GuideLine]
    verified_from: int
    partially_verified_from: int


class Conclusion(ApiModel):
    worst_mistake: str
    corrective_action: str


class EvaluationDetail(ApiModel):
    run_id: UUID
    goal: str
    drawn_at: datetime
    data_deleted_at: datetime | None
    cases: list[EvaluationCase]
    trust_guide: TrustGuide
    conclusion: Conclusion | None


# --- The report ------------------------------------------------------------------------


class Measure(ApiModel):
    key: str
    # Empty if these cases do not allow the figure to be worked out.
    value: Decimal | None
    unit: Literal["percent", "count", "points", "rating"]


class CategoryResult(ApiModel):
    category: Category
    cases: int
    correct: int
    incorrect: int
    not_judged: int
    accuracy: int | None
    measures: list[Measure]


class EvaluationReport(ApiModel):
    run_id: UUID
    goal: str
    drawn_at: datetime
    finished_at: datetime
    evaluators: int
    cases: int
    correct: int
    incorrect: int
    not_judged: int
    accuracy: int | None
    categories: list[CategoryResult]
    worst_mistake: str
    corrective_action: str
    businesses_checked: int
    ai_cost: Decimal
    search_cost: Decimal
    ai_cost_per_checked_business: Decimal | None
    search_cost_per_checked_business: Decimal | None
    # AI and search together. A lead is a business that ended as verified.
    businesses_verified: int
    cost_per_verified_lead: Decimal | None
    # The same with the partially verified ones, which campaigns may address too.
    businesses_usable: int
    cost_per_usable_lead: Decimal | None
    # Every run together, since this app was started.
    total_ai_cost: Decimal
    limitations: list[str]
