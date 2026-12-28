"""Step 10: turn the evidence into scores and a status. No model is involved."""

from collections import Counter
from typing import Any

from sqlalchemy import select

from app.db import transaction
from app.graph.runtime import Step
from app.graph.state import AcquisitionState
from app.models import RunBusiness
from app.services import verification


async def trust_scoring(state: AcquisitionState, step: Step) -> dict[str, Any]:
    async with transaction() as session:
        chosen = await session.scalars(
            select(RunBusiness.business_id).where(
                RunBusiness.research_run_id == step.run_id, RunBusiness.selected_for_verification
            )
        )
        results = await verification.score(session, step.run_id, list(chosen))
    step.summary = {"scored": len(results), **Counter(r.status for r in results)}
    return {}
