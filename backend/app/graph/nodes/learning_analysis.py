"""Looks at the outcomes of one campaign and suggests what to try next. Started by a person, outside the run."""

from typing import Any
from uuid import UUID

from app.db import transaction
from app.graph.contracts import LearningDraft
from app.graph.runtime import RunError, Step
from app.graph.state import LearningState
from app.services import learning


async def learning_analysis(state: LearningState, step: Step) -> dict[str, Any]:
    campaign_id = UUID(state["campaign_id"])
    async with transaction() as session:
        # False if this event was handled before and is delivered again.
        if not await learning.has_new_outcomes(session, campaign_id):
            return {}
        found = await learning.findings(session, campaign_id)
    prompt = learning.prompt_for(found)
    step.summary = {"testers": found.testers}
    question = prompt
    for attempt in ("first", "corrected"):
        draft = await step.ask_model(
            task="campaign",
            prompt_name="learning_analyst",
            prompt=question,
            schema=LearningDraft,
            effort="low",
            about={"campaign": str(campaign_id), "draft": attempt},
        )
        points, faults = learning.check(draft, found.figures)
        if points:
            break
        question = (
            f"{prompt}\n\nThis is your first answer:\n{draft.model_dump_json(indent=1)}\n\n"
            "It cannot be used:\n" + "\n".join(f"- {f}" for f in faults) + "\n\nAnswer again without these faults."
        )
    else:
        raise RunError("The model's conclusions did not pass the checks, so none was saved.")
    async with transaction() as session:
        learning.save(session, campaign_id, found, points)
    step.summary |= {"recommendations": len(points), "left_out": len(faults)}
    return {}
