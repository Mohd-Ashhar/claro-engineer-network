from uuid import UUID

from fastapi import APIRouter

from app.db import Session
from app.graph.contracts import BUSINESS_CATEGORIES, MAX_QUERIES, MIN_QUERIES, QUERY_CATEGORIES
from app.schemas.common import Envelope
from app.schemas.runs import GoalCreate, GoalCreated, GoalOptions, RunStarted
from app.security import Authenticated, Operator
from app.services import runs
from app.services.geography import geography

router = APIRouter(prefix="/goals", tags=["goals"])


@router.get("/options")
async def options(_: Authenticated) -> Envelope[GoalOptions]:
    area = geography()
    return Envelope(
        data=GoalOptions(
            state=area.state,
            districts=area.districts,
            categories=list(BUSINESS_CATEGORIES),
            query_categories=list(QUERY_CATEGORIES),
            languages=["en", "te"],
            min_queries=MIN_QUERIES,
            max_queries=MAX_QUERIES,
        )
    )


@router.post("", status_code=201)
async def create_goal(body: GoalCreate, user: Operator, session: Session) -> Envelope[GoalCreated]:
    goal = await runs.create_goal(session, user.id, body)
    return Envelope(data=GoalCreated(goal_id=goal.id, status="created"))


@router.post("/{goal_id}/run", status_code=202)
async def start_run(goal_id: UUID, _: Operator, session: Session) -> Envelope[RunStarted]:
    run = await runs.start_run(session, goal_id)
    return Envelope(data=RunStarted(research_run_id=run.id, status="pending"))
