from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import Field, StringConstraints

from app.graph.contracts import (
    MAX_QUERIES,
    MIN_QUERIES,
    BusinessCategory,
    Language,
    PlannedQuery,
    QueryCategory,
    SearchPlan,
)
from app.schemas.common import ApiModel, RequestModel

RunStatus = Literal["pending", "running", "paused", "completed", "failed", "cancelled"]
LogStatus = Literal["started", "succeeded", "failed", "skipped"]


class GoalOptions(ApiModel):
    """What the goal form can offer."""

    state: str
    districts: list[str]
    categories: list[str]
    query_categories: list[str]
    languages: list[str]
    min_queries: int
    max_queries: int


class GoalCreate(RequestModel):
    goal: Annotated[str, StringConstraints(min_length=10, max_length=1000)]
    target_count: Annotated[int, Field(ge=1, le=200)]
    district: Annotated[str, StringConstraints(min_length=2, max_length=60)]
    state: Annotated[str, StringConstraints(min_length=2, max_length=60)]
    categories: list[BusinessCategory] = []
    languages: Annotated[list[Language], Field(min_length=1)] = ["en", "te"]


class GoalCreated(ApiModel):
    goal_id: UUID
    status: str


class RunStarted(ApiModel):
    research_run_id: UUID
    status: RunStatus


class QueryInput(RequestModel):
    query: Annotated[str, StringConstraints(min_length=5, max_length=200)]
    category: QueryCategory
    reason: Annotated[str, StringConstraints(max_length=300)] = ""

    def planned(self) -> PlannedQuery:
        return PlannedQuery(query=self.query, category=self.category, reason=self.reason)


class PlanConfirm(RequestModel):
    """Leave queries out to accept the plan as it is."""

    queries: Annotated[list[QueryInput], Field(min_length=MIN_QUERIES, max_length=MAX_QUERIES)] | None = None


class RunListItem(ApiModel):
    id: UUID
    goal: str
    district: str
    status: RunStatus
    current_stage: str | None
    businesses_discovered: int
    businesses_verified: int
    estimated_cost: Decimal
    created_at: datetime


class Stage(ApiModel):
    key: str
    label: str
    state: Literal["pending", "running", "waiting", "done", "failed"]
    started_at: datetime | None
    duration_ms: int | None
    failures: int
    summary: dict[str, Any]
    error_message: str | None


class RunMetrics(ApiModel):
    queries: int
    sources: int
    sources_failed: int
    sources_read: int
    businesses: int
    # If every undecided pair turns out to be the same business.
    businesses_at_least: int
    businesses_target: int
    duplicates_merged: int
    duplicates_undecided: int
    evidence: int
    chosen_for_check: int
    # Checked in depth, whatever the outcome, and then by outcome.
    businesses_verified: int
    verification_statuses: dict[str, int]
    errors: int
    retries: int
    total_tokens: int
    ai_cost: Decimal
    search_cost: Decimal


class RunReport(ApiModel):
    """How the run ended. Every figure comes from stored rows."""

    businesses: int
    businesses_at_least: int
    duplicates_merged: int
    checked: int
    # Checked businesses by the outcome of the check, and by the band of their trust score.
    verification_statuses: dict[str, int]
    trust_distribution: dict[str, int]
    verified: int
    needs_review: int
    # Campaigns by status.
    campaigns: dict[str, int]
    offers_proposed: int
    budget_proposed: Decimal
    budget_committed: Decimal
    ai_cost: Decimal
    search_cost: Decimal
    sources_failed: int
    limitations: list[str]


class RunReview(ApiModel):
    """A person has closed the research, which sets the day its data is deleted."""

    reviewed_at: datetime
    reviewed_by: str | None
    delete_after: datetime
    deleted_at: datetime | None


class RunDetail(RunListItem):
    goal_id: UUID
    target_count: int
    plan: SearchPlan | None
    awaiting: Literal["plan_confirmation", "campaign_approval"] | None
    stages: list[Stage]
    metrics: RunMetrics
    # Written when the last campaign has been decided.
    report: RunReport | None
    review: RunReview | None
    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None


class ExecutionLog(ApiModel):
    id: UUID
    research_run_id: UUID | None
    agent_name: str
    node_name: str
    tool_name: str | None
    execution_status: LogStatus
    attempt: int
    duration_ms: int | None
    model: str | None
    input_tokens: int
    output_tokens: int
    estimated_cost: Decimal
    cost_category: str
    input_summary: dict[str, Any]
    output_summary: dict[str, Any]
    error_message: str | None
    created_at: datetime


class OutboxEvent(ApiModel):
    id: int
    research_run_id: UUID
    event_type: str
    status: Literal["pending", "done", "dead"]
    attempts: int
    last_error: str | None
    created_at: datetime
    processed_at: datetime | None
