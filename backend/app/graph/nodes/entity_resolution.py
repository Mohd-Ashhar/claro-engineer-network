"""Step 7: join records of the same business and ask a person about the doubtful ones."""

from typing import Any

from sqlalchemy import func, select

from app.db import transaction
from app.graph.contracts import ConfirmedGoal
from app.graph.runtime import Step
from app.graph.state import AcquisitionState
from app.models import ResearchRun, RunBusiness
from app.services import businesses, verification


async def entity_resolution(state: AcquisitionState, step: Step) -> dict[str, Any]:
    target = ConfirmedGoal.model_validate(state["parsed_goal"]).discovery_target
    async with transaction() as session:
        merged = await businesses.resolve_duplicates(session, step.run_id)
        # A record joined now may have been scored in an earlier run.
        await verification.rescore(session, merged)
        total = await businesses.count_discovered(session, step.run_id)
        undecided = await businesses.undecided_in_run(session, step.run_id)
        based_in = await session.scalar(
            select(func.count())
            .select_from(RunBusiness)
            .where(RunBusiness.research_run_id == step.run_id, RunBusiness.area_match == "based_in")
        )
        step.summary = {
            "businesses": total,
            "different_businesses_at_least": await businesses.at_least(session, step.run_id, undecided),
            "target": target,
            "based_in_area": based_in or 0,
            "only_serve_area": total - (based_in or 0),
            "merged": len(merged),
            "for_a_person_to_check": len(undecided),
        }
        run = await session.get_one(ResearchRun, step.run_id)
        run.final_summary = {**(run.final_summary or {}), "discovery": step.summary}
    return {}
