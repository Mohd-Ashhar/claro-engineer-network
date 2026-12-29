"""Step 13: check every campaign from what is stored and queue the sound ones for a person. No model is involved."""

from typing import Any

from app.db import transaction
from app.graph.runtime import Step
from app.graph.state import AcquisitionState
from app.models import ResearchRun
from app.services import campaigns


async def offer_validator(state: AcquisitionState, step: Step) -> dict[str, Any]:
    async with transaction() as session:
        step.summary = await campaigns.finish_drafts(session, step.run_id)
        run = await session.get_one(ResearchRun, step.run_id)
        run.final_summary = {**(run.final_summary or {}), "campaigns": step.summary}
    return {}
