"""Step 16: sum up the run from what is stored. No model is involved."""

from typing import Any

from app.db import transaction
from app.graph.runtime import Step
from app.graph.state import AcquisitionState
from app.models import ResearchRun
from app.services import run_summary


async def final_summary(state: AcquisitionState, step: Step) -> dict[str, Any]:
    async with transaction() as session:
        run = await session.get_one(ResearchRun, step.run_id)
        report = await run_summary.summarise(session, run)
        run.final_summary = {**(run.final_summary or {}), "report": report.model_dump(mode="json")}
    step.summary = {
        "businesses": report.businesses,
        "verified": report.verified,
        "campaigns": sum(report.campaigns.values()),
        "limitations": len(report.limitations),
    }
    return {}
