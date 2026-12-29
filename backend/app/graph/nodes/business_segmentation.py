"""Step 11: sort the checked businesses into groups. No model is involved."""

from typing import Any

from app.db import transaction
from app.graph.runtime import Step
from app.graph.state import AcquisitionState
from app.services import segmentation


async def business_segmentation(state: AcquisitionState, step: Step) -> dict[str, Any]:
    async with transaction() as session:
        members = await segmentation.build_segments(session, step.run_id)
    step.summary = {"groups": len(members), "businesses": sum(members.values()), **members}
    return {}
