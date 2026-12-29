from datetime import date, datetime
from uuid import UUID

from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Cost, CreatedAt, Json, JsonList, PrimaryId, fk


class Registration(Base):
    __tablename__ = "registrations"
    id: Mapped[PrimaryId]
    campaign_id: Mapped[UUID] = fk("campaigns.id")
    submission_id: Mapped[UUID]
    full_name: Mapped[str]
    display_name: Mapped[str]
    business_name: Mapped[str | None]
    member_type: Mapped[str]
    district: Mapped[str]
    state: Mapped[str]
    years_experience: Mapped[int]
    solar_experience: Mapped[bool]
    services: Mapped[JsonList] = mapped_column(server_default="[]")
    consent_given: Mapped[bool]
    consent_version: Mapped[str]
    registered_at: Mapped[CreatedAt]
    created_at: Mapped[CreatedAt]


class LeaderboardPoint(Base):
    __tablename__ = "leaderboard_points"
    id: Mapped[PrimaryId]
    registration_id: Mapped[UUID] = fk("registrations.id")
    points: Mapped[int]
    reason: Mapped[str]
    created_at: Mapped[CreatedAt]


class CampaignEvent(Base):
    __tablename__ = "campaign_events"
    id: Mapped[PrimaryId]
    campaign_id: Mapped[UUID] = fk("campaigns.id")
    event_type: Mapped[str]
    registration_id: Mapped[UUID | None] = fk("registrations.id")
    tester_identifier: Mapped[str | None]
    recorded_by: Mapped[UUID | None] = fk("users.id")
    event_metadata: Mapped[Json] = mapped_column(server_default="{}")
    created_at: Mapped[CreatedAt]


class LearningRecommendation(Base):
    __tablename__ = "learning_recommendations"
    id: Mapped[PrimaryId]
    campaign_id: Mapped[UUID] = fk("campaigns.id")
    recommendation: Mapped[str]
    supporting_metrics: Mapped[Json]
    sample_size: Mapped[int]
    confidence_level: Mapped[str]
    created_at: Mapped[CreatedAt]


class AgentExecutionLog(Base):
    __tablename__ = "agent_execution_logs"
    id: Mapped[PrimaryId]
    research_run_id: Mapped[UUID | None] = fk("research_runs.id")
    agent_name: Mapped[str]
    node_name: Mapped[str]
    tool_name: Mapped[str | None]
    input_summary: Mapped[Json] = mapped_column(server_default="{}")
    output_summary: Mapped[Json] = mapped_column(server_default="{}")
    execution_status: Mapped[str]
    attempt: Mapped[int] = mapped_column(server_default="1")
    duration_ms: Mapped[int | None]
    model: Mapped[str | None]
    input_tokens: Mapped[int] = mapped_column(server_default="0")
    output_tokens: Mapped[int] = mapped_column(server_default="0")
    estimated_cost: Mapped[Cost]
    cost_category: Mapped[str] = mapped_column(server_default="none")
    error_message: Mapped[str | None]
    created_at: Mapped[CreatedAt]


class AiEvaluation(Base):
    __tablename__ = "ai_evaluations"
    id: Mapped[PrimaryId]
    research_run_id: Mapped[UUID] = fk("research_runs.id")
    business_id: Mapped[UUID | None] = fk("businesses.id")
    evaluation_category: Mapped[str]
    case_key: Mapped[str]
    ai_output: Mapped[Json]
    human_assessment: Mapped[Json | None]
    passed: Mapped[bool | None]
    outcome: Mapped[Json | None]
    evaluator_id: Mapped[UUID | None] = fk("users.id")
    evaluator_notes: Mapped[str | None]
    assessed_at: Mapped[datetime | None]
    created_at: Mapped[CreatedAt]


class EvaluationConclusion(Base):
    __tablename__ = "evaluation_conclusions"
    research_run_id: Mapped[UUID] = fk("research_runs.id", primary_key=True)
    worst_mistake: Mapped[str]
    corrective_action: Mapped[str]
    written_by: Mapped[UUID] = fk("users.id")
    updated_at: Mapped[CreatedAt]


class ProviderPrice(Base):
    __tablename__ = "provider_pricing"
    id: Mapped[PrimaryId]
    provider: Mapped[str]
    sku: Mapped[str]
    min_prompt_tokens: Mapped[int]
    input_per_mtok: Mapped[Cost]
    output_per_mtok: Mapped[Cost]
    cache_read_per_mtok: Mapped[Cost]
    cache_write_per_mtok: Mapped[Cost]
    per_unit: Mapped[Cost]
    source_note: Mapped[str]
    effective_from: Mapped[date]
