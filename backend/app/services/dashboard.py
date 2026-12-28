"""Dashboard figures. Every number is a count of stored rows."""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AcquisitionGoal, BudgetPool, Business, Campaign, Registration, ResearchRun
from app.schemas.dashboard import (
    BudgetStatus,
    DashboardSummary,
    RecentCampaign,
    RecentRegistration,
    RecentRun,
)


async def budget_status(session: AsyncSession) -> BudgetStatus:
    pool = (await session.scalars(select(BudgetPool).where(BudgetPool.name == "global"))).one()
    proposed, spent = (
        await session.execute(
            select(
                func.coalesce(
                    func.sum(Campaign.proposed_budget).filter(Campaign.campaign_status == "pending_approval"), 0
                ),
                func.coalesce(func.sum(Campaign.spent_budget), 0),
            )
        )
    ).one()
    return BudgetStatus(
        total_limit=pool.total_limit,
        committed=pool.committed_amount,
        remaining=pool.total_limit - pool.committed_amount,
        proposed=proposed,
        spent=spent,
    )


async def dashboard_summary(session: AsyncSession) -> DashboardSummary:
    canonical = Business.merged_into_id.is_(None)
    counts = (
        await session.execute(
            select(
                select(func.count()).select_from(ResearchRun).scalar_subquery(),
                select(func.count()).select_from(Business).where(canonical).scalar_subquery(),
                select(func.count())
                .select_from(Business)
                .where(canonical, Business.verification_status == "verified")
                .scalar_subquery(),
                select(func.count())
                .select_from(Business)
                .where(canonical, Business.verification_status == "needs_review")
                .scalar_subquery(),
                select(func.count())
                .select_from(Campaign)
                .where(Campaign.campaign_status == "pending_approval")
                .scalar_subquery(),
                select(func.count()).select_from(Registration).scalar_subquery(),
            )
        )
    ).one()
    runs = await session.execute(
        select(ResearchRun, AcquisitionGoal.original_goal)
        .join(AcquisitionGoal, AcquisitionGoal.id == ResearchRun.goal_id)
        .order_by(ResearchRun.created_at.desc())
        .limit(5)
    )
    campaigns = await session.scalars(select(Campaign).order_by(Campaign.created_at.desc()).limit(5))
    registrations = await session.scalars(select(Registration).order_by(Registration.registered_at.desc()).limit(5))
    return DashboardSummary(
        research_runs=counts[0],
        businesses_discovered=counts[1],
        businesses_verified=counts[2],
        businesses_needing_review=counts[3],
        campaigns_awaiting_approval=counts[4],
        registrations=counts[5],
        budget=await budget_status(session),
        recent_runs=[
            RecentRun(
                id=run.id,
                goal=goal,
                status=run.status,
                current_node=run.current_node,
                businesses_discovered=run.total_businesses_discovered,
                created_at=run.created_at,
            )
            for run, goal in runs
        ],
        recent_campaigns=[RecentCampaign.model_validate(c) for c in campaigns],
        recent_registrations=[RecentRegistration.model_validate(r) for r in registrations],
    )
