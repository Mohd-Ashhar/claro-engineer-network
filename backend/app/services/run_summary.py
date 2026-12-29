"""The report at the end of a run, worked out from stored rows. No model is involved."""

from collections import Counter

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Campaign, CampaignOffer, ResearchRun, VerificationResult
from app.schemas.runs import RunMetrics, RunReport
from app.services import runs
from app.services.budget import required_budget


def trust_band(score: int) -> str:
    """The borders are the ones the status rules use."""
    return "75_to_100" if score >= 75 else "55_to_74" if score >= 55 else "below_55"


async def summarise(session: AsyncSession, run: ResearchRun) -> RunReport:
    await session.refresh(run, ["goal"])
    figures = await runs.metrics(session, run)
    scores = await session.scalars(
        select(VerificationResult.evidence_trust_score).where(VerificationResult.research_run_id == run.id)
    )
    campaigns = list(await session.scalars(select(Campaign).where(Campaign.research_run_id == run.id)))
    offers = await session.scalar(
        select(func.count())
        .select_from(CampaignOffer)
        .join(Campaign, Campaign.id == CampaignOffer.campaign_id)
        .where(Campaign.research_run_id == run.id)
    )
    statuses = Counter(c.campaign_status for c in campaigns)
    return RunReport(
        businesses=figures.businesses,
        businesses_at_least=figures.businesses_at_least,
        duplicates_merged=figures.duplicates_merged,
        checked=figures.businesses_verified,
        verification_statuses=figures.verification_statuses,
        trust_distribution=Counter(trust_band(int(s)) for s in scores),
        verified=figures.verification_statuses.get("verified", 0),
        needs_review=figures.verification_statuses.get("needs_review", 0),
        campaigns=statuses,
        offers_proposed=offers or 0,
        budget_proposed=sum((c.proposed_budget for c in campaigns), start=required_budget([])),
        budget_committed=sum((c.committed_budget for c in campaigns), start=required_budget([])),
        ai_cost=figures.ai_cost,
        search_cost=figures.search_cost,
        sources_failed=figures.sources_failed,
        limitations=limitations(figures, statuses, wanted=run.goal.target_count),
    )


def limitations(figures: RunMetrics, campaigns: Counter[str], *, wanted: int) -> list[str]:
    """What the reader has to know before relying on the result."""
    verified = figures.verification_statuses.get("verified", 0)
    weak = figures.verification_statuses.get("insufficient_evidence", 0)
    unread = figures.sources_failed
    unchecked = figures.businesses - figures.businesses_verified
    undecided, drafts = figures.duplicates_undecided, campaigns["draft"]
    found = [
        (
            figures.businesses_at_least < figures.businesses_target,
            f"The search found at least {_count(figures.businesses_at_least, 'business', 'businesses')}. "
            f"The target was {figures.businesses_target}.",
        ),
        (verified < wanted, f"{verified} of the {wanted} partners asked for could be fully verified."),
        (weak > 0, f"There was too little evidence for {weak} of {figures.businesses_verified} checked businesses."),
        (unchecked > 0, f"{_count(unchecked, 'business was', 'businesses were')} found but not checked in depth."),
        (undecided > 0, f"{_count(undecided, 'pair', 'pairs')} of records may be the same business. A person decides."),
        (unread > 0, f"{unread} of {figures.sources} sources could not be read."),
        (drafts > 0, f"{_count(drafts, 'campaign is', 'campaigns are')} still in draft with open problems."),
    ]
    return [text for applies, text in found if applies]


def _count(number: int, one: str, many: str) -> str:
    return f"{number} {one if number == 1 else many}"
