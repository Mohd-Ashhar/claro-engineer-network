"""What to try next, learned from recorded outcomes. The model words it; code supplies and checks the figures."""

import json
import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import AppError, not_found
from app.graph.contracts import LearningDraft, LearningPoint
from app.models import Campaign, CampaignEvent, LearningRecommendation, WorkflowEvent
from app.schemas import network as schemas
from app.services import analytics, outbox
from app.services.redaction import clean
from app.services.registration_rules import registration_rules
from app.services.wording import check_statements, tidy

MOST_POINTS = 3


@dataclass(frozen=True)
class Findings:
    """What the model is given."""

    figures: Mapping[str, int]
    about: Mapping[str, Any]
    testers: int
    # When the figures were read. Outcomes recorded later are new.
    read_at: datetime


async def request(session: AsyncSession, campaign_id: UUID) -> None:
    """Ask the worker for an analysis. It costs money, so only one runs, and only if there is something new."""
    # The lock lets two clicks queue.
    campaign = await session.get(Campaign, campaign_id, with_for_update=True)
    if campaign is None:
        raise not_found("Campaign")
    if not (await analytics.of_campaign(session, campaign_id)).response.testers:
        raise AppError(409, "no_outcomes", "Record what at least one tester did first.")
    latest = await _latest_request(session, campaign_id)
    if latest is not None and latest.status == "pending":
        raise AppError(409, "already_running", "The outcomes are already being analysed.")
    if not await has_new_outcomes(session, campaign_id):
        raise AppError(409, "nothing_new", "No outcome was recorded or removed since the last analysis.")
    await outbox.enqueue(
        session,
        run_id=campaign.research_run_id,
        event_type="learning_requested",
        dedupe_key=f"learning_requested:{uuid4()}",
        payload={"campaign_id": str(campaign_id)},
    )


async def _latest_request(session: AsyncSession, campaign_id: UUID) -> WorkflowEvent | None:
    return await session.scalar(
        select(WorkflowEvent)
        .where(
            WorkflowEvent.event_type == "learning_requested",
            WorkflowEvent.payload["campaign_id"].astext == str(campaign_id),
        )
        .order_by(WorkflowEvent.id.desc())
        .limit(1)
    )


async def has_new_outcomes(session: AsyncSession, campaign_id: UUID) -> bool:
    last = await session.scalar(
        select(LearningRecommendation)
        .where(LearningRecommendation.campaign_id == campaign_id)
        .order_by(LearningRecommendation.created_at.desc())
        .limit(1)
    )
    testers, newest = (
        await session.execute(
            select(func.count(CampaignEvent.tester_identifier.distinct()), func.max(CampaignEvent.created_at)).where(
                CampaignEvent.campaign_id == campaign_id, CampaignEvent.tester_identifier.is_not(None)
            )
        )
    ).one()
    if not testers:
        return False
    return last is None or newest > last.created_at or testers != last.sample_size


async def read(session: AsyncSession, campaign_id: UUID) -> schemas.Recommendations:
    if await session.get(Campaign, campaign_id) is None:
        raise not_found("Campaign")
    rows = await session.scalars(
        select(LearningRecommendation)
        .where(LearningRecommendation.campaign_id == campaign_id)
        .order_by(LearningRecommendation.created_at.desc(), LearningRecommendation.id)
    )
    latest = await _latest_request(session, campaign_id)
    failed = latest is not None and latest.status == "dead"
    return schemas.Recommendations(
        items=[
            schemas.Recommendation(
                id=r.id,
                recommendation=r.recommendation,
                observation=r.supporting_metrics["observation"],
                figures=r.supporting_metrics["figures"],
                sample_size=r.sample_size,
                confidence_level=r.confidence_level,
                created_at=r.created_at,
            )
            for r in rows
        ],
        analysis="running" if latest and latest.status == "pending" else "failed" if failed else "idle",
        error=latest.last_error if latest and failed else None,
        new_outcomes=await has_new_outcomes(session, campaign_id),
    )


# --- For the workflow ---------------------------------------------------------


async def findings(session: AsyncSession, campaign_id: UUID) -> Findings:
    campaign = await session.get_one(Campaign, campaign_id)
    own, overview = await analytics.of_campaign(session, campaign_id), await analytics.overview(session)
    r = own.response
    figures: dict[str, int | None] = {
        "testers": r.testers,
        "opened": r.opened,
        "joined": r.joined,
        "ignored": r.ignored,
        "join_rate_percent": r.join_rate,
        "registrations": r.registrations,
        **{f"{o.offer_type}_named_most_important": o.named_most_important for o in own.offers},
    }
    others = [c for c in overview.campaigns if c.campaign_id != campaign_id and c.response.tests]
    if others:
        tests = sum(c.response.tests for c in others)
        figures["other_campaigns_testers"] = tests
        figures["other_campaigns_join_rate_percent"] = round(100 * sum(c.response.joined for c in others) / tests)
    return Findings(
        figures={k: v for k, v in figures.items() if v is not None},
        about={
            "campaign": {
                "angle": campaign.campaign_angle,
                "value_proposition": campaign.value_proposition,
                "group": campaign.target_audience,
                "offers": [o.name for o in own.offers],
            },
            "comments_by_testers": [e.comment for e in own.events if e.comment][:30],
        },
        testers=r.testers,
        read_at=(await session.scalar(select(func.now()))),  # type: ignore[arg-type]
    )


def prompt_for(found: Findings) -> str:
    body = {**found.about, "figures": found.figures}
    return f"The campaign and its outcomes:\n{json.dumps(body, ensure_ascii=False, indent=1)}"


def check(draft: LearningDraft, figures: Collection[str]) -> tuple[list[LearningPoint], list[str]]:
    """The points that can be used, and what is wrong with the others."""
    usable, faults = [], []
    for number, point in enumerate(draft.points[:MOST_POINTS], 1):
        texts = [tidy(clean(point.observation)), tidy(clean(point.recommendation))]
        based_on = list(dict.fromkeys(point.based_on))
        if not all(texts):
            faults.append(f"Point {number} has an empty text.")
        elif unknown := [f for f in based_on if f not in figures]:
            faults.append(f"Point {number} names figures that were not given: {', '.join(unknown)}.")
        elif not based_on:
            faults.append(f"Point {number} does not say which figures it is based on.")
        elif any(re.search(r"\d", t) for t in texts):
            faults.append(f"Point {number} writes a number. The figures are shown next to it.")
        elif problems := check_statements(texts):
            faults.append(f"Point {number}: {problems[0].message}")
        else:
            usable.append(LearningPoint(observation=texts[0], recommendation=texts[1], based_on=based_on))
    return usable, faults or (["There is no point at all."] if not usable else [])


def save(session: AsyncSession, campaign_id: UUID, found: Findings, points: Collection[LearningPoint]) -> None:
    for point in points:
        session.add(
            LearningRecommendation(
                campaign_id=campaign_id,
                recommendation=point.recommendation,
                supporting_metrics={
                    "observation": point.observation,
                    "figures": {name: found.figures[name] for name in point.based_on},
                },
                sample_size=found.testers,
                confidence_level=registration_rules().confidence(found.testers),
                created_at=found.read_at,
            )
        )
