"""Step 1: read the goal, then check every statement against the text and the supported area."""

import re
from typing import Any
from uuid import UUID

from app.db import transaction
from app.graph.contracts import ConfirmedGoal, ParsedGoal, SearchPlan
from app.graph.runtime import RunError, Step
from app.graph.state import AcquisitionState
from app.models import AcquisitionGoal, ResearchRun
from app.services.geography import coverage_message, geography


async def goal_parser(state: AcquisitionState, step: Step) -> dict[str, Any]:
    parsed = await step.ask_model(
        task="planning",
        prompt_name="goal_parser",
        prompt=f"The request:\n{state['original_goal']}",
        schema=ParsedGoal,
        effort="low",
    )
    async with transaction() as session:
        goal = await session.get_one(AcquisitionGoal, UUID(state["goal_id"]))
        confirmed = check_goal(parsed, goal)
        if not goal.target_categories:
            goal.target_categories = list(confirmed.categories)
        run = await session.get_one(ResearchRun, step.run_id)
        run.search_plan = SearchPlan(goal=confirmed).model_dump(mode="json")
    step.summary = {
        "districts": confirmed.districts,
        "target_count": confirmed.target_count,
        "categories": confirmed.categories,
        "notes": len(confirmed.notes),
    }
    return {"parsed_goal": confirmed.model_dump(mode="json")}


def check_goal(parsed: ParsedGoal, goal: AcquisitionGoal) -> ConfirmedGoal:
    """Rules, not model output, decide the area and the numbers."""
    if not parsed.is_partner_search:
        raise RunError("This goal does not ask for solar installation partners. Rewrite it and start again.")

    area, text = geography(), goal.original_goal
    # Ignore a place the model reports but the goal does not contain.
    named = [p for p in parsed.places_named if p.strip() and p.strip().lower() in text.lower()]
    outside = [p for p in named if area.district_of(p) is None and not area.is_wider_area(p)]
    if outside:
        raise RunError(coverage_message(outside))

    notes = []
    if named and all(area.is_wider_area(p) for p in named):
        notes.append(f"The goal names {', '.join(named)}. The search is limited to {' and '.join(area.districts)}.")
    if (
        parsed.target_count is not None
        and parsed.target_count != goal.target_count
        and re.search(rf"(?<!\d){parsed.target_count}(?!\d)", text)
    ):
        notes.append(
            f"The goal text says {parsed.target_count} partners and the form says {goal.target_count}. "
            f"The form is used."
        )
    main = goal.target_district
    return ConfirmedGoal(
        target_count=goal.target_count,
        discovery_target=max(goal.discovery_target, goal.target_count),
        # The two districts adjoin and are researched together, chosen one first.
        districts=[main, *(d for d in area.districts if d != main)],
        state=area.state,
        categories=goal.target_categories or parsed.categories or ["solar_contractor", "installation_agency"],
        languages=goal.target_languages,
        requirements=parsed.requirements[:10],
        notes=notes,
    )
