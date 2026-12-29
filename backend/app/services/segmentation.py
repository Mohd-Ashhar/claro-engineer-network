"""Sorts the checked businesses of a run into groups for campaigns. No model is involved.

The group follows from the solar work that the sources state, and the reason for it is taken from the
score, so it rests on the same evidence. A business is left out if it is not at least partially verified or
if nothing proves that it works in the area.
"""

from collections.abc import Iterable, Mapping
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.graph.contracts import SegmentKey
from app.models import BusinessSegment, SegmentMember, VerificationResult
from app.services.campaign_rules import campaign_rules


def segment_of(status: str, fit_breakdown: Iterable[Mapping[str, Any]]) -> SegmentKey | None:
    """The group a business belongs to, or None if no campaign may address it."""
    rules = campaign_rules()
    bands = {line["dimension"]: line["band"] for line in fit_breakdown}
    if status not in rules.audience.statuses or bands.get("coverage") not in rules.audience.coverage:
        return None
    return next((key for key, rule in rules.segments.items() if rule.solar_work == bands.get("solar_services")), None)


def reason_for(trust_breakdown: Iterable[Mapping[str, Any]]) -> str:
    reasons = {line["dimension"]: line["reason"] for line in trust_breakdown}
    return f"{reasons['solar']} {reasons['location']}"


async def build_segments(session: AsyncSession, run_id: UUID) -> dict[str, int]:
    """Create the groups that have members, and count them. Doing it again replaces the members."""
    rules = campaign_rules()
    groups: dict[SegmentKey, dict[UUID, str]] = {}
    for result in await session.scalars(
        select(VerificationResult)
        .where(VerificationResult.research_run_id == run_id)
        .order_by(VerificationResult.evidence_trust_score.desc(), VerificationResult.business_id)
    ):
        if key := segment_of(result.verification_status, result.fit_breakdown):
            groups.setdefault(key, {})[result.business_id] = reason_for(result.trust_breakdown)

    in_run = select(BusinessSegment.id).where(BusinessSegment.research_run_id == run_id)
    await session.execute(delete(SegmentMember).where(SegmentMember.segment_id.in_(in_run)))
    for key, members in groups.items():
        rule = rules.segments[key]
        values = {
            "segment_name": rule.name,
            "segment_description": rule.description,
            "selection_criteria": {
                "verification_status": rules.audience.statuses,
                "coverage": rules.audience.coverage,
                "solar_work": rule.solar_work,
                "rules_version": rules.version,
            },
        }
        segment_id = await session.scalar(
            insert(BusinessSegment)
            .values(research_run_id=run_id, segment_key=key, **values)
            .on_conflict_do_update(
                index_elements=[BusinessSegment.research_run_id, BusinessSegment.segment_key], set_=values
            )
            .returning(BusinessSegment.id)
        )
        await session.execute(
            insert(SegmentMember).values(
                [{"segment_id": segment_id, "business_id": i, "fit_reason": reason} for i, reason in members.items()]
            )
        )
    return {key: len(groups[key]) for key in rules.segments if key in groups}
