from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAt, Json, JsonList, Money, PrimaryId, fk


class BusinessSegment(Base):
    __tablename__ = "business_segments"
    id: Mapped[PrimaryId]
    research_run_id: Mapped[UUID] = fk("research_runs.id")
    segment_key: Mapped[str]
    segment_name: Mapped[str]
    segment_description: Mapped[str]
    selection_criteria: Mapped[Json] = mapped_column(server_default="{}")
    members_deleted: Mapped[int] = mapped_column(server_default="0")
    created_at: Mapped[CreatedAt]


class SegmentMember(Base):
    __tablename__ = "business_segment_members"
    id: Mapped[PrimaryId]
    segment_id: Mapped[UUID] = fk("business_segments.id")
    business_id: Mapped[UUID] = fk("businesses.id")
    fit_reason: Mapped[str]
    created_at: Mapped[CreatedAt]


class Campaign(Base):
    __tablename__ = "campaigns"
    id: Mapped[PrimaryId]
    research_run_id: Mapped[UUID] = fk("research_runs.id")
    segment_id: Mapped[UUID] = fk("business_segments.id")
    campaign_name: Mapped[str]
    campaign_angle: Mapped[str]
    value_proposition: Mapped[str]
    target_audience: Mapped[str]
    campaign_objective: Mapped[str]
    rationale: Mapped[str]
    campaign_status: Mapped[str] = mapped_column(server_default="draft")
    version: Mapped[int] = mapped_column(server_default="1")
    problems: Mapped[JsonList] = mapped_column(server_default="[]")
    proposed_budget: Mapped[Money]
    committed_budget: Mapped[Money]
    spent_budget: Mapped[Money]
    approved_by: Mapped[UUID | None] = fk("users.id")
    approved_at: Mapped[datetime | None]
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[CreatedAt]


class CampaignMessage(Base):
    __tablename__ = "campaign_messages"
    id: Mapped[PrimaryId]
    campaign_id: Mapped[UUID] = fk("campaigns.id")
    language: Mapped[str]
    message_type: Mapped[str]
    subject: Mapped[str | None]
    message_body: Mapped[str]
    follow_up_body: Mapped[str | None]
    generated_by_ai: Mapped[bool] = mapped_column(server_default="true")
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[CreatedAt]


class CampaignOffer(Base):
    __tablename__ = "campaign_offers"
    id: Mapped[PrimaryId]
    campaign_id: Mapped[UUID] = fk("campaigns.id")
    offer_type: Mapped[str]
    offer_description: Mapped[str]
    reward_per_engineer: Mapped[Money]
    target_participants: Mapped[int]
    total_allocated_budget: Mapped[Money]
    eligibility_conditions: Mapped[JsonList] = mapped_column(server_default="[]")
    created_at: Mapped[CreatedAt]


class BudgetPool(Base):
    __tablename__ = "budget_pools"
    id: Mapped[PrimaryId]
    name: Mapped[str]
    total_limit: Mapped[Money]
    committed_amount: Mapped[Money]
    updated_at: Mapped[CreatedAt]


class Approval(Base):
    __tablename__ = "approvals"
    id: Mapped[PrimaryId]
    campaign_id: Mapped[UUID] = fk("campaigns.id")
    reviewer_id: Mapped[UUID] = fk("users.id")
    action: Mapped[str]
    comments: Mapped[str | None]
    campaign_version: Mapped[int]
    previous_status: Mapped[str]
    new_status: Mapped[str]
    created_at: Mapped[CreatedAt]


class CampaignInvitation(Base):
    __tablename__ = "campaign_invitations"
    id: Mapped[PrimaryId]
    campaign_id: Mapped[UUID] = fk("campaigns.id")
    token_hash: Mapped[str]
    activated_at: Mapped[CreatedAt]
