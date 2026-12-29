"""Step 14: wait until a reviewer has decided on the campaigns. The workflow cannot decide for them."""

from typing import Any

from langgraph.types import interrupt
from sqlalchemy import func, select

from app.db import transaction
from app.graph.runtime import Step
from app.graph.state import AcquisitionState
from app.models import Campaign
from app.services import invitations

# A draft with open problems does not hold up the run. If someone completes it later, its approval is still acted on.
WAITING = ("pending_approval", "needs_revision")


async def human_approval(state: AcquisitionState, step: Step) -> dict[str, Any]:
    # The database decides what is approved. The value passed when the workflow
    # resumes is ignored, so a stray or repeated wake-up only pauses it again.
    while True:
        async with transaction() as session:
            to_open = await invitations.waiting_for_activation(session, step.run_id)
            rows = await session.execute(
                select(Campaign.campaign_status, func.count())
                .where(Campaign.research_run_id == step.run_id)
                .group_by(Campaign.campaign_status)
            )
            counts = {status: count for status, count in rows}
        step.summary = counts
        if to_open or not any(counts.get(status) for status in WAITING):
            return {"campaigns_to_open": [str(i) for i in to_open]}
        interrupt({"waiting_for": "campaign_approval"})
