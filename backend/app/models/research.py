from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, Cost, CreatedAt, Json, JsonList, PrimaryId, fk


class User(Base):
    __tablename__ = "users"
    id: Mapped[UUID] = mapped_column(primary_key=True)
    full_name: Mapped[str | None]
    email: Mapped[str]
    role: Mapped[str]
    is_active: Mapped[bool]
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[CreatedAt]


class AcquisitionGoal(Base):
    __tablename__ = "acquisition_goals"
    id: Mapped[PrimaryId]
    created_by: Mapped[UUID] = fk("users.id")
    original_goal: Mapped[str]
    target_count: Mapped[int]
    discovery_target: Mapped[int] = mapped_column(server_default="50")
    target_district: Mapped[str]
    target_state: Mapped[str]
    target_categories: Mapped[JsonList] = mapped_column(server_default="[]")
    target_languages: Mapped[JsonList] = mapped_column(server_default='["en", "te"]')
    research_status: Mapped[str] = mapped_column(server_default="created")
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[CreatedAt]


class ResearchRun(Base):
    __tablename__ = "research_runs"
    id: Mapped[PrimaryId]
    goal_id: Mapped[UUID] = fk("acquisition_goals.id")
    status: Mapped[str] = mapped_column(server_default="pending")
    current_node: Mapped[str | None]
    execution_config: Mapped[Json] = mapped_column(server_default="{}")
    search_plan: Mapped[Json | None]
    final_summary: Mapped[Json | None]
    # The figures of the run, once the rows they were counted from have been deleted.
    final_metrics: Mapped[Json | None]
    total_businesses_discovered: Mapped[int] = mapped_column(server_default="0")
    total_businesses_verified: Mapped[int] = mapped_column(server_default="0")
    total_errors: Mapped[int] = mapped_column(server_default="0")
    total_tokens: Mapped[int] = mapped_column(server_default="0")
    estimated_ai_cost: Mapped[Cost]
    estimated_search_cost: Mapped[Cost]
    error_message: Mapped[str | None]
    locked_by: Mapped[str | None]
    heartbeat_at: Mapped[datetime | None]
    started_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]
    reviewed_by: Mapped[UUID | None] = fk("users.id")
    reviewed_at: Mapped[datetime | None]
    purge_after: Mapped[datetime | None]
    purged_at: Mapped[datetime | None]
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[CreatedAt]

    goal: Mapped[AcquisitionGoal] = relationship(lazy="raise")


class SearchQuery(Base):
    __tablename__ = "search_queries"
    id: Mapped[PrimaryId]
    research_run_id: Mapped[UUID] = fk("research_runs.id")
    query: Mapped[str]
    category: Mapped[str]
    source_provider: Mapped[str]
    execution_status: Mapped[str] = mapped_column(server_default="pending")
    results_count: Mapped[int] = mapped_column(server_default="0")
    error_message: Mapped[str | None]
    created_at: Mapped[CreatedAt]


class SourceDocument(Base):
    __tablename__ = "source_documents"
    id: Mapped[PrimaryId]
    research_run_id: Mapped[UUID] = fk("research_runs.id")
    search_query_id: Mapped[UUID | None] = fk("search_queries.id")
    source_url: Mapped[str]
    canonical_url: Mapped[str]
    source_type: Mapped[str]
    source_name: Mapped[str]
    publisher_family: Mapped[str]
    access_mode: Mapped[str]
    content_hash: Mapped[str | None]
    content_text: Mapped[str | None]
    extracted_content: Mapped[Json] = mapped_column(server_default="{}")
    redaction_counts: Mapped[Json] = mapped_column(server_default="{}")
    retrieved_at: Mapped[CreatedAt]
    published_at: Mapped[datetime | None]
    date_basis: Mapped[str] = mapped_column(server_default="none")
    extraction_status: Mapped[str] = mapped_column(server_default="pending")
    error_message: Mapped[str | None]
    created_at: Mapped[CreatedAt]


class WorkflowEvent(Base):
    __tablename__ = "workflow_outbox"
    id: Mapped[int] = mapped_column(primary_key=True)
    research_run_id: Mapped[UUID] = fk("research_runs.id")
    event_type: Mapped[str]
    dedupe_key: Mapped[str]
    payload: Mapped[Json] = mapped_column(server_default="{}")
    status: Mapped[str] = mapped_column(server_default="pending")
    attempts: Mapped[int] = mapped_column(server_default="0")
    available_at: Mapped[CreatedAt]
    locked_until: Mapped[datetime | None]
    last_error: Mapped[str | None]
    created_at: Mapped[CreatedAt]
    processed_at: Mapped[datetime | None]
