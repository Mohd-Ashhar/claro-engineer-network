"""Goals and research runs: creation, plan confirmation, and which worker owns a run."""

from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import ColumnElement, and_, func, not_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, joinedload

from app.config import get_settings
from app.errors import AppError, not_found, require_no_contact_details
from app.graph.contracts import PlannedQuery, SearchPlan
from app.graph.state import STAGES
from app.models import (
    AcquisitionGoal,
    AgentExecutionLog,
    BusinessEvidence,
    Campaign,
    ResearchRun,
    RunBusiness,
    SearchQuery,
    User,
)
from app.models import DuplicateCandidate as Duplicate
from app.models import SourceDocument as Source
from app.schemas.runs import GoalCreate, RunDetail, RunListItem, RunMetrics, RunReview, Stage
from app.services import execution_log, outbox
from app.services.businesses import at_least, undecided_in_run
from app.services.geography import coverage_message, geography
from app.services.redaction import redact_text
from app.services.search_plan import select_queries

ACTIVE = ("pending", "running", "paused")


def _awaits_approval() -> ColumnElement[bool]:
    """The research is done and only the decisions on its campaigns are open."""
    waiting = and_(ResearchRun.status == "paused", ResearchRun.current_node == "human_approval")
    return func.coalesce(waiting, False)


# A run that keeps bringing its worker down is stopped rather than retried forever.
MAX_RECOVERIES = 5


# --- Requests from people --------------------------------------------------


async def create_goal(session: AsyncSession, user_id: UUID, body: GoalCreate) -> AcquisitionGoal:
    area = geography()
    if body.state.lower() != area.state.lower():
        raise AppError(422, "outside_area", coverage_message([body.state]))
    district = area.district_of(body.district)
    if district is None:
        raise AppError(422, "outside_area", coverage_message([body.district]))
    require_no_contact_details(body.goal)
    goal = AcquisitionGoal(
        created_by=user_id,
        original_goal=body.goal,
        target_count=body.target_count,
        discovery_target=max(50, body.target_count),
        target_district=district,
        target_state=area.state,
        target_categories=list(dict.fromkeys(body.categories)),
        target_languages=list(dict.fromkeys(body.languages)),
    )
    session.add(goal)
    await session.flush()
    return goal


async def start_run(session: AsyncSession, goal_id: UUID) -> ResearchRun:
    # Locking the goal means two clicks cannot start two runs.
    goal = await session.get(AcquisitionGoal, goal_id, with_for_update=True)
    if goal is None:
        raise not_found("Goal")
    active = await session.scalar(
        select(ResearchRun.id).where(
            ResearchRun.goal_id == goal_id, ResearchRun.status.in_(ACTIVE), not_(_awaits_approval())
        )
    )
    if active:
        raise AppError(409, "already_running", "Research for this goal is already under way.", {"run_id": str(active)})
    run = ResearchRun(id=uuid4(), goal_id=goal_id, status="pending")
    session.add(run)
    goal.research_status = "running"
    await session.flush()
    return run


async def _locked_run(session: AsyncSession, run_id: UUID) -> ResearchRun:
    run = await session.get(ResearchRun, run_id, with_for_update=True)
    if run is None:
        raise not_found("Research run")
    return run


async def confirm_plan(
    session: AsyncSession, run_id: UUID, user_id: UUID, queries: list[PlannedQuery] | None
) -> ResearchRun:
    run = await _locked_run(session, run_id)
    plan = SearchPlan.model_validate(run.search_plan) if run.search_plan else None
    if plan and plan.confirmed_at:
        raise AppError(409, "already_confirmed", "This plan has already been confirmed.")
    if plan is None or run.status != "paused" or run.current_node != "plan_confirmation":
        raise AppError(409, "not_waiting", "This run is not waiting for a plan to be confirmed.")
    if queries is not None:
        require_no_contact_details(*(q.query for q in queries))
        kept, removed = select_queries(queries)
        if removed.get("outside_area"):
            covered = " or ".join(geography().districts)
            raise AppError(422, "outside_area", f"Every query must name a place in {covered}.")
        if removed.get("too_similar"):
            raise AppError(422, "duplicate_queries", "Two queries are almost the same. Change or remove one.")
        plan.edited = [q.query for q in kept] != [q.query for q in plan.queries]
        plan.queries = kept
    plan.confirmed_at, plan.confirmed_by = datetime.now(UTC), user_id
    run.search_plan = plan.model_dump(mode="json")
    # Same transaction as the decision above: neither can be saved without the other.
    await outbox.enqueue(
        session, run_id=run_id, event_type="plan_confirmed", dedupe_key=f"plan_confirmed:{run_id}", payload={}
    )
    return run


async def cancel(session: AsyncSession, run_id: UUID) -> ResearchRun:
    run = await _locked_run(session, run_id)
    if run.status not in ACTIVE:
        raise AppError(409, "not_active", "Only research that is under way can be cancelled.")
    if run.status == "paused" and run.current_node == "human_approval":
        raise AppError(409, "research_done", "The research is done. Decide on its campaigns instead.")
    run.status, run.locked_by, run.completed_at = "cancelled", None, datetime.now(UTC)
    await execution_log.close_interrupted(session, run_id)
    await _set_goal_status(session, run.goal_id, "cancelled")
    return run


async def resume_failed(session: AsyncSession, run_id: UUID) -> ResearchRun:
    """Continue a failed run from the last step that finished."""
    run = await _locked_run(session, run_id)
    if run.status != "failed":
        raise AppError(409, "not_failed", "Only a failed run can be resumed.")
    if run.reviewed_at is not None:
        raise AppError(409, "run_reviewed", "This research is closed: it has been marked as reviewed.")
    run.status, run.error_message, run.completed_at = "pending", None, None
    run.execution_config = {**run.execution_config, "recoveries": 0}
    await _set_goal_status(session, run.goal_id, "running")
    return run


async def _set_goal_status(session: AsyncSession, goal_id: UUID, status: str) -> None:
    await session.execute(update(AcquisitionGoal).where(AcquisitionGoal.id == goal_id).values(research_status=status))


# --- Ownership by workers ---------------------------------------------------


def _abandoned() -> ColumnElement[bool]:
    lease = timedelta(seconds=get_settings().run_lease_seconds)
    return and_(
        ResearchRun.status == "running",
        or_(ResearchRun.heartbeat_at.is_(None), ResearchRun.heartbeat_at < func.now() - lease),
    )


async def claim_next(session: AsyncSession, worker: str) -> UUID | None:
    """Take a new run, or one whose worker has stopped."""
    run = await session.scalar(
        select(ResearchRun)
        .where(or_(ResearchRun.status == "pending", _abandoned()))
        .order_by(ResearchRun.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    return run.id if run is not None and await _take(session, run, worker) else None


async def claim_for_event(session: AsyncSession, run_id: UUID, worker: str) -> str:
    """Take the run an event belongs to. Returns 'claimed', 'busy' or 'finished'."""
    run = await session.scalar(
        select(ResearchRun)
        .where(
            ResearchRun.id == run_id,
            or_(ResearchRun.status.in_(("pending", "paused")), _abandoned()),
        )
        .with_for_update(skip_locked=True)
    )
    if run is not None:
        return "claimed" if await _take(session, run, worker) else "finished"
    status = await session.scalar(select(ResearchRun.status).where(ResearchRun.id == run_id))
    # A run that has ended does not go on, but a decision on one of its campaigns still counts.
    return "busy" if status in ACTIVE else "finished"


async def _take(session: AsyncSession, run: ResearchRun, worker: str) -> bool:
    config: dict[str, Any] = dict(run.execution_config)
    if run.status == "running":
        config["recoveries"] = config.get("recoveries", 0) + 1
        await execution_log.close_interrupted(session, run.id)
        if config["recoveries"] > MAX_RECOVERIES:
            run.status, run.locked_by, run.completed_at = "failed", None, datetime.now(UTC)
            run.error_message = "The run stopped its worker several times, so it was not tried again."
            await _set_goal_status(session, run.goal_id, "failed")
            return False
    await session.execute(
        update(ResearchRun)
        .where(ResearchRun.id == run.id)
        .values(
            status="running",
            locked_by=worker,
            heartbeat_at=func.now(),
            started_at=func.coalesce(ResearchRun.started_at, func.now()),
            execution_config=config,
        )
    )
    return True


async def heartbeat(session: AsyncSession, run_id: UUID, worker: str) -> bool:
    """False means the run was cancelled or another worker now owns it."""
    found = await session.scalar(
        update(ResearchRun)
        .where(ResearchRun.id == run_id, ResearchRun.locked_by == worker, ResearchRun.status == "running")
        .values(heartbeat_at=func.now())
        .returning(ResearchRun.id)
    )
    return found is not None


async def settle(session: AsyncSession, run_id: UUID, worker: str, status: str, error: str | None = None) -> bool:
    """Record how the run ended, unless this worker no longer owns it."""
    finished = status in ("completed", "failed")
    goal_id = await session.scalar(
        update(ResearchRun)
        .where(ResearchRun.id == run_id, ResearchRun.locked_by == worker, ResearchRun.status == "running")
        .values(
            status=status,
            locked_by=None,
            error_message=redact_text(error)[0][:1000] if error else None,
            completed_at=func.now() if finished else None,
        )
        .returning(ResearchRun.goal_id)
    )
    if goal_id is not None and finished:
        await _set_goal_status(session, goal_id, status)
    return goal_id is not None


async def release(session: AsyncSession, run_id: UUID, worker: str) -> None:
    """Hand the run back at once, for example when the worker is shutting down."""
    await session.execute(
        update(ResearchRun)
        .where(ResearchRun.id == run_id, ResearchRun.locked_by == worker, ResearchRun.status == "running")
        .values(locked_by=None, heartbeat_at=None)
    )


# --- Reading ----------------------------------------------------------------


async def list_runs(session: AsyncSession, *, offset: int, limit: int) -> tuple[list[RunListItem], int]:
    total = await session.scalar(select(func.count()).select_from(ResearchRun)) or 0
    rows = await session.scalars(
        select(ResearchRun)
        .options(joinedload(ResearchRun.goal))
        .order_by(ResearchRun.created_at.desc())
        .offset(offset)
        .limit(limit)
    )
    return [_list_item(r) for r in rows], total


def _list_item(run: ResearchRun) -> RunListItem:
    return RunListItem(
        id=run.id,
        goal=run.goal.original_goal,
        district=run.goal.target_district,
        status=run.status,
        current_stage=STAGES.get(run.current_node or ""),
        businesses_discovered=run.total_businesses_discovered,
        businesses_verified=run.total_businesses_verified,
        estimated_cost=run.estimated_ai_cost + run.estimated_search_cost,
        created_at=run.created_at,
    )


async def run_detail(session: AsyncSession, run_id: UUID) -> RunDetail:
    run = await session.get(ResearchRun, run_id, options=[joinedload(ResearchRun.goal)])
    if run is None:
        raise not_found("Research run")
    plan = SearchPlan.model_validate(run.search_plan) if run.search_plan else None
    return RunDetail(
        **_list_item(run).model_dump(),
        goal_id=run.goal_id,
        target_count=run.goal.target_count,
        plan=plan,
        awaiting=_awaiting(run, plan),
        stages=await _stages(session, run),
        metrics=await metrics(session, run),
        report=(run.final_summary or {}).get("report"),
        review=await _review(session, run),
        error_message=run.error_message,
        started_at=run.started_at,
        completed_at=run.completed_at,
    )


async def _review(session: AsyncSession, run: ResearchRun) -> RunReview | None:
    if run.reviewed_at is None:
        return None
    reviewer = await session.get(User, run.reviewed_by)
    return RunReview(
        reviewed_at=run.reviewed_at,
        reviewed_by=(reviewer.full_name or reviewer.email) if reviewer else None,
        delete_after=run.purge_after,
        deleted_at=run.purged_at,
    )


def _awaiting(run: ResearchRun, plan: SearchPlan | None) -> Literal["plan_confirmation", "campaign_approval"] | None:
    if run.status != "paused":
        return None
    if run.current_node == "human_approval":
        return "campaign_approval"
    return "plan_confirmation" if plan and not plan.confirmed_at else None


async def _stages(session: AsyncSession, run: ResearchRun) -> list[Stage]:
    """Built from logged events. A stage with no event has not started.

    The approval is read from the campaigns, because people can also decide after the run has ended.
    """
    log = AgentExecutionLog
    rows = await session.scalars(
        select(log).where(log.research_run_id == run.id, log.tool_name.is_(None)).order_by(log.created_at)
    )
    latest: dict[str, AgentExecutionLog] = {}
    failures: dict[str, int] = {}
    for row in rows:
        latest[row.node_name] = row
        failures[row.node_name] = failures.get(row.node_name, 0) + (row.execution_status == "failed")
    campaigns = set(
        await session.scalars(
            select(Campaign.campaign_status).where(
                Campaign.research_run_id == run.id, Campaign.campaign_status != "draft"
            )
        )
    )
    stages = []
    for key, label in STAGES.items():
        entry = latest.get(key)
        state = "pending"
        if entry is not None:
            state = {"started": "running", "succeeded": "done", "failed": "failed", "skipped": "waiting"}[
                entry.execution_status
            ]
        if key == "human_approval" and campaigns:
            state = "waiting" if campaigns & {"pending_approval", "needs_revision"} else "done"
        stages.append(
            Stage(
                key=key,
                label=label,
                state=state,
                started_at=entry.created_at if entry else None,
                duration_ms=entry.duration_ms if entry else None,
                failures=failures.get(key, 0),
                summary=entry.output_summary if entry else {},
                error_message=entry.error_message if entry else None,
            )
        )
    return stages


async def metrics(session: AsyncSession, run: ResearchRun) -> RunMetrics:
    if run.final_metrics is not None:
        return RunMetrics.model_validate(run.final_metrics)

    async def count(model: Any, *where: ColumnElement[bool]) -> int:
        query = select(func.count()).select_from(model).where(model.research_run_id == run.id, *where)
        return await session.scalar(query) or 0

    log, later = AgentExecutionLog, aliased(AgentExecutionLog)
    ran_again = (
        select(later.id)
        .where(
            later.research_run_id == log.research_run_id,
            later.node_name == log.node_name,
            later.tool_name.is_(None),
            later.attempt > log.attempt,
        )
        .correlate(log)
        .exists()
    )
    undecided = await undecided_in_run(session, run.id)
    return RunMetrics(
        queries=await count(SearchQuery),
        sources=await count(Source),
        sources_failed=await count(Source, Source.extraction_status.in_(("failed", "blocked"))),
        sources_read=await count(Source, Source.access_mode == "fetched"),
        businesses=await count(RunBusiness),
        businesses_at_least=await at_least(session, run.id, undecided),
        businesses_target=run.goal.discovery_target,
        duplicates_merged=await count(Duplicate, Duplicate.decision.in_(("auto_merged", "human_merged"))),
        duplicates_undecided=len(undecided),
        evidence=await count(BusinessEvidence),
        chosen_for_check=await count(RunBusiness, RunBusiness.selected_for_verification.is_(True)),
        businesses_verified=run.total_businesses_verified,
        verification_statuses=(run.final_summary or {}).get("verification", {}),
        errors=run.total_errors,
        # Failed steps that ran again. A step that waited for a person and went on is not a retry.
        retries=await count(log, log.tool_name.is_(None), log.execution_status == "failed", ran_again),
        total_tokens=run.total_tokens,
        ai_cost=run.estimated_ai_cost,
        search_cost=run.estimated_search_cost,
    )
