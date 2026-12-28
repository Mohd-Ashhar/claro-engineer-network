"""Step 3: wait until an operator has confirmed the plan, then save it as search queries."""

from typing import Any

from langgraph.types import interrupt
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.db import transaction
from app.graph.contracts import SearchPlan
from app.graph.runtime import Step
from app.graph.state import AcquisitionState
from app.models import ResearchRun, SearchQuery


async def plan_confirmation(state: AcquisitionState, step: Step) -> dict[str, Any]:
    # The database decides whether the plan is confirmed. The value passed when
    # the workflow resumes is ignored, so a stray wake-up only pauses it again.
    while (plan := await _confirmed_plan(step)) is None:
        interrupt({"waiting_for": "plan_confirmation"})

    async with transaction() as session:
        await session.execute(
            insert(SearchQuery)
            .values(
                [
                    {
                        "research_run_id": step.run_id,
                        "query": q.query,
                        "category": q.category,
                        "source_provider": "tavily",
                    }
                    for q in plan.queries
                ]
            )
            .on_conflict_do_nothing()
        )
        ids = await session.scalars(
            select(SearchQuery.id).where(SearchQuery.research_run_id == step.run_id).order_by(SearchQuery.created_at)
        )
        query_ids = [str(i) for i in ids]
    step.summary = {"queries": len(query_ids), "edited": plan.edited}
    return {"search_queries": query_ids}


async def _confirmed_plan(step: Step) -> SearchPlan | None:
    async with transaction() as session:
        run = await session.get_one(ResearchRun, step.run_id)
        plan = SearchPlan.model_validate(run.search_plan)
    return plan if plan.confirmed_at else None
