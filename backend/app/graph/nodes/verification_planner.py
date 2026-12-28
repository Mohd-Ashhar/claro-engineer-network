"""Step 8: choose the businesses to check in depth. No model is involved."""

from typing import Any

from sqlalchemy import func, select

from app.db import transaction
from app.graph.contracts import ConfirmedGoal
from app.graph.runtime import Step
from app.graph.state import AcquisitionState
from app.models import RunBusiness
from app.services import verification


async def verification_planner(state: AcquisitionState, step: Step) -> dict[str, Any]:
    target = ConfirmedGoal.model_validate(state["parsed_goal"]).target_count
    async with transaction() as session:
        chosen = await verification.select_for_check(session, step.run_id, target)
        found = await session.scalar(
            select(func.count()).select_from(RunBusiness).where(RunBusiness.research_run_id == step.run_id)
        )
    step.summary = {"businesses": found, "chosen_for_check": len(chosen)}
    return {}
