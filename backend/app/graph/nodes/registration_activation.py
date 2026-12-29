"""Step 15: open the registration page of every approved campaign. Nothing is sent to anyone."""

from typing import Any

from app.db import transaction
from app.graph.runtime import Step
from app.graph.state import AcquisitionState
from app.services import invitations


async def registration_activation(state: AcquisitionState, step: Step) -> dict[str, Any]:
    async with transaction() as session:
        opened = await invitations.activate(session, step.run_id)
    step.summary = {"opened": len(opened), "campaigns": [str(i) for i in opened]}
    return {"campaigns_to_open": []}
