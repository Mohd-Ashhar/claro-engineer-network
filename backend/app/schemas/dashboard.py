from datetime import datetime
from decimal import Decimal
from uuid import UUID

from app.schemas.common import ApiModel


class Me(ApiModel):
    id: UUID
    email: str
    full_name: str | None
    role: str


class BudgetStatus(ApiModel):
    total_limit: Decimal
    committed: Decimal
    remaining: Decimal
    proposed: Decimal
    spent: Decimal


class RecentRun(ApiModel):
    id: UUID
    goal: str
    status: str
    current_node: str | None
    businesses_discovered: int
    created_at: datetime


class RecentCampaign(ApiModel):
    id: UUID
    campaign_name: str
    campaign_status: str
    created_at: datetime


class RecentRegistration(ApiModel):
    id: UUID
    display_name: str
    district: str
    member_type: str
    registered_at: datetime


class DashboardSummary(ApiModel):
    research_runs: int
    businesses_discovered: int
    businesses_verified: int
    businesses_needing_review: int
    campaigns_awaiting_approval: int
    registrations: int
    budget: BudgetStatus
    recent_runs: list[RecentRun]
    recent_campaigns: list[RecentCampaign]
    recent_registrations: list[RecentRegistration]
