"""Step 2: draft search queries, then remove the ones that would find nothing new."""

import json
from typing import Any

from app.db import transaction
from app.graph.contracts import (
    MIN_QUERIES,
    QUERY_CATEGORIES,
    ConfirmedGoal,
    QueryDraft,
    SearchPlan,
)
from app.graph.runtime import RunError, Step
from app.graph.state import AcquisitionState
from app.models import ResearchRun
from app.services.geography import geography
from app.services.search_plan import select_queries


async def research_planner(state: AcquisitionState, step: Step) -> dict[str, Any]:
    goal = ConfirmedGoal.model_validate(state["parsed_goal"])
    places: dict[str, list[str]] = {}
    for place, district in geography().places.items():
        places.setdefault(district, []).append(place.title())
    request = {
        "wanted_partners": goal.target_count,
        "business_types": goal.categories,
        "requirements": goal.requirements,
        "state": goal.state,
        "places_by_district": {d: places[d] for d in goal.districts},
    }
    draft = await step.ask_model(
        task="planning",
        prompt_name="research_planner",
        prompt=f"Plan the searches for:\n{json.dumps(request, ensure_ascii=False, indent=1)}",
        schema=QueryDraft,
        effort="medium",
    )
    queries, removed = select_queries(draft.queries)
    if len(queries) < MIN_QUERIES:
        raise RunError("The research plan came back too small to use. Try again.")
    missing = [c for c in QUERY_CATEGORIES if all(q.category != c for q in queries)]
    notes = [f"No query covers {c.replace('_', ' ')}. Add one if you need it." for c in missing]
    plan = SearchPlan(goal=goal, queries=queries, notes=notes)
    async with transaction() as session:
        run = await session.get_one(ResearchRun, step.run_id)
        run.search_plan = plan.model_dump(mode="json")
    step.summary = {
        "drafted": len(draft.queries),
        "kept": len(queries),
        **{f"removed_{k}": n for k, n in removed.items()},
    }
    return {}
