"""Goal to confirmed plan, through the API, the worker and the outbox."""

import asyncio
from collections.abc import AsyncIterator, Callable
from decimal import Decimal
from typing import Any

import httpx
import psycopg
import pytest

from app import worker as worker_module
from app.db import transaction
from app.graph.build import build_graph
from app.graph.runtime import Dependencies
from app.llm.base import LLMError, Usage
from app.services import costs, runs
from app.worker import Worker, checkpointer
from tests.fakes import FakeLLM, parsed_goal, query_draft

GOAL = {
    "goal": "Find 20 reliable solar installers near Warangal",
    "target_count": 20,
    "district": "Warangal",
    "state": "Telangana",
}


@pytest.fixture
async def make_worker(admin: Any) -> AsyncIterator[Callable[..., Worker]]:
    # Each test starts with an empty queue.
    admin.execute("update research_runs set status = 'cancelled' where status in ('pending', 'running', 'paused')")
    admin.execute("delete from workflow_outbox")
    async with checkpointer() as saver:
        yield lambda llm, name="worker-1": Worker(build_graph(Dependencies(llm=llm), saver), name)


@pytest.fixture
def start(client: httpx.AsyncClient, auth: Any) -> Callable[..., Any]:
    async def begin(**changes: Any) -> str:
        headers = auth("operations_manager")
        goal = await client.post("/api/v1/goals", json={**GOAL, **changes}, headers=headers)
        assert goal.status_code == 201, goal.text
        run = await client.post(f"/api/v1/goals/{goal.json()['data']['goal_id']}/run", headers=headers)
        assert run.status_code == 202, run.text
        return str(run.json()["data"]["research_run_id"])

    return begin


async def read(client: httpx.AsyncClient, headers: Any, run_id: str) -> dict[str, Any]:
    return (await client.get(f"/api/v1/runs/{run_id}", headers=headers)).json()["data"]  # type: ignore[no-any-return]


async def drain(worker: Worker) -> int:
    count = 0
    while await worker.run_once():
        count += 1
    return count


async def test_goal_becomes_a_confirmed_plan(
    client: httpx.AsyncClient, auth: Any, admin: Any, start: Any, make_worker: Any
) -> None:
    llm, headers = FakeLLM(), auth("operations_manager")
    worker, run_id = make_worker(llm), await start()
    assert (await read(client, headers, run_id))["status"] == "pending"

    await drain(worker)
    run = await read(client, headers, run_id)
    assert (run["status"], run["awaiting"]) == ("paused", "plan_confirmation")
    assert [s["state"] for s in run["stages"]] == ["done", "done", "waiting"]
    assert len(run["plan"]["queries"]) == 12
    assert run["metrics"]["queries"] == 0  # Nothing is saved as a query before confirmation.

    # Two calls of 1,000 input and 200 output tokens at $0.10 and $0.50 per million.
    assert Decimal(run["metrics"]["ai_cost"]) == Decimal("0.0004")
    assert run["metrics"]["total_tokens"] == 2400

    kept = [{k: q[k] for k in ("query", "category")} for q in run["plan"]["queries"][:7]]
    kept[0]["query"] = "solar engineering company Hanamkonda"
    done = await client.post(f"/api/v1/runs/{run_id}/confirm-plan", json={"queries": kept}, headers=headers)
    assert done.status_code == 200, done.text
    assert (done.json()["data"]["status"], done.json()["data"]["awaiting"]) == ("paused", None)
    again = await client.post(f"/api/v1/runs/{run_id}/confirm-plan", json={}, headers=headers)
    assert (again.status_code, again.json()["error"]["code"]) == (409, "already_confirmed")

    await drain(worker)
    run = await read(client, headers, run_id)
    assert (run["status"], run["plan"]["edited"], run["metrics"]["queries"]) == ("completed", True, 7)
    assert llm.calls == ["ParsedGoal", "QueryDraft"]  # Resuming repeated no model call.
    saved = {
        r["query"] for r in admin.execute("select query from search_queries where research_run_id = %s", (run_id,))
    }
    assert saved == {q["query"] for q in kept}

    logs = (await client.get(f"/api/v1/runs/{run_id}/logs", headers=headers)).json()
    assert logs["meta"]["total"] == 6  # Three steps, one of them twice, and two model calls.
    assert {e["execution_status"] for e in logs["data"]} == {"succeeded", "skipped"}


async def test_repeated_and_stray_events_change_nothing(
    client: httpx.AsyncClient, auth: Any, admin: Any, start: Any, make_worker: Any
) -> None:
    llm, headers = FakeLLM(), auth("operations_manager")
    worker, run_id = make_worker(llm), await start()
    await drain(worker)

    def wake(key: str) -> None:
        admin.execute(
            "insert into workflow_outbox (research_run_id, event_type, dedupe_key) values (%s, 'plan_confirmed', %s)",
            (run_id, f"{key}:{run_id}"),
        )

    wake("stray")  # Nobody has confirmed, so the run must pause again.
    await drain(worker)
    assert (await read(client, headers, run_id))["awaiting"] == "plan_confirmation"

    await client.post(f"/api/v1/runs/{run_id}/confirm-plan", json={}, headers=headers)
    await drain(worker)
    wake("repeat")
    await drain(worker)
    run = await read(client, headers, run_id)
    assert (run["status"], run["metrics"]["queries"]) == ("completed", 12)
    states = admin.execute("select status from workflow_outbox where research_run_id = %s", (run_id,)).fetchall()
    assert [s["status"] for s in states] == ["done"] * 3


async def test_another_worker_continues_after_a_crash(
    client: httpx.AsyncClient, auth: Any, admin: Any, start: Any, make_worker: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    dying, headers = FakeLLM(), auth("admin")
    dying.hold["QueryDraft"], dying.reached["QueryDraft"] = asyncio.Event(), asyncio.Event()
    run_id = await start()

    async def no_goodbye(*_: Any) -> None:
        """A killed process releases nothing."""

    with monkeypatch.context() as patch:
        patch.setattr(runs, "release", no_goodbye)
        task = asyncio.create_task(make_worker(dying, "worker-1").run_once())
        await asyncio.wait_for(dying.reached["QueryDraft"].wait(), 10)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    healthy = FakeLLM()
    second = make_worker(healthy, "worker-2")
    assert await second.run_once() is False  # The lease is still valid.
    admin.execute("update research_runs set heartbeat_at = now() - interval '10 minutes' where id = %s", (run_id,))
    await drain(second)

    run = await read(client, headers, run_id)
    assert (run["status"], run["awaiting"]) == ("paused", "plan_confirmation")
    assert healthy.calls == ["QueryDraft"]  # The finished first step was not repeated.
    assert run["metrics"]["retries"] == 1
    interrupted = admin.execute(
        "select count(*) n from agent_execution_logs where research_run_id = %s"
        " and error_message = 'Stopped before finishing.'",
        (run_id,),
    ).fetchone()
    assert interrupted["n"] == 2  # The step and its model call.


async def test_failed_run_can_be_resumed(client: httpx.AsyncClient, auth: Any, start: Any, make_worker: Any) -> None:
    llm, headers = FakeLLM(QueryDraft=LLMError("rate_limited", "Try again soon.")), auth("operations_manager")
    worker, run_id = make_worker(llm), await start()
    await drain(worker)
    run = await read(client, headers, run_id)
    assert (run["status"], run["error_message"]) == ("failed", "Try again soon.")
    assert [s["state"] for s in run["stages"]] == ["done", "failed", "pending"]

    llm.replies["QueryDraft"] = query_draft()
    assert (await client.post(f"/api/v1/runs/{run_id}/resume", headers=headers)).status_code == 200
    await drain(worker)
    assert (await read(client, headers, run_id))["awaiting"] == "plan_confirmation"
    assert llm.calls == ["ParsedGoal", "QueryDraft", "QueryDraft"]


async def test_unusable_reply_gets_one_more_try_and_both_are_charged(
    client: httpx.AsyncClient, auth: Any, start: Any, make_worker: Any
) -> None:
    bad = LLMError("cut_off", "Cut off.", retryable=True, model="claude-haiku-5-5", usage=Usage(1000, 200))
    replies = iter([bad, parsed_goal()])
    worker, run_id = make_worker(FakeLLM(ParsedGoal=lambda: next(replies))), await start()
    await drain(worker)
    run = await read(client, auth("reviewer"), run_id)
    assert run["awaiting"] == "plan_confirmation"
    assert Decimal(run["metrics"]["ai_cost"]) == Decimal("0.0006")
    assert run["metrics"]["errors"] == 1


async def test_run_stops_at_its_spending_limit(
    client: httpx.AsyncClient, auth: Any, start: Any, make_worker: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(worker_module.get_settings(), "max_run_cost_usd", Decimal("0.0002"))
    llm = FakeLLM()
    worker, run_id = make_worker(llm), await start()
    await drain(worker)
    run = await read(client, auth("reviewer"), run_id)
    assert (run["status"], llm.calls) == ("failed", ["ParsedGoal"])  # The second call was never made.
    assert "spending limit of $0.0002" in run["error_message"]


async def test_goal_text_outside_the_area_stops_the_run(
    client: httpx.AsyncClient, auth: Any, start: Any, make_worker: Any
) -> None:
    llm = FakeLLM(ParsedGoal=parsed_goal(places_named=["Hyderabad"]))
    worker, run_id = make_worker(llm), await start(goal="Find 20 solar installers in Hyderabad")
    await drain(worker)
    run = await read(client, auth("reviewer"), run_id)
    assert run["status"] == "failed"
    assert "covers Warangal and Hanamkonda only" in run["error_message"]


async def test_cancelling_stops_a_running_step(
    client: httpx.AsyncClient, auth: Any, start: Any, make_worker: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(worker_module.get_settings(), "run_lease_seconds", 0.4)
    llm, headers = FakeLLM(), auth("operations_manager")
    llm.hold["ParsedGoal"], llm.reached["ParsedGoal"] = asyncio.Event(), asyncio.Event()
    run_id = await start()
    task = asyncio.create_task(make_worker(llm).run_once())
    await asyncio.wait_for(llm.reached["ParsedGoal"].wait(), 10)
    assert (await client.post(f"/api/v1/runs/{run_id}/cancel", headers=headers)).status_code == 200
    await asyncio.wait_for(task, 5)
    run = await read(client, headers, run_id)
    assert (run["status"], run["stages"][0]["state"]) == ("cancelled", "failed")


async def test_undeliverable_event_dies_and_can_be_retried(
    client: httpx.AsyncClient, auth: Any, admin: Any, start: Any, make_worker: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    worker, run_id, headers = make_worker(FakeLLM()), await start(), auth("admin")
    await drain(worker)
    await client.post(f"/api/v1/runs/{run_id}/confirm-plan", json={}, headers=headers)

    async def broken(*_: Any) -> str:
        raise psycopg.OperationalError("connection lost, call 9876543210")

    due = "update workflow_outbox set available_at = now() where research_run_id = %s"
    with monkeypatch.context() as patch:
        patch.setattr(runs, "claim_for_event", broken)
        for _ in range(8):
            assert await worker.run_once()
            admin.execute(due, (run_id,))
        assert await worker.run_once() is False  # Dead events are left alone.

    dead = (await client.get("/api/v1/system/outbox?status=dead", headers=headers)).json()["data"]
    assert [(e["research_run_id"], e["attempts"]) for e in dead] == [(run_id, 8)]
    assert "9876543210" not in dead[0]["last_error"]

    retry = f"/api/v1/system/outbox/{dead[0]['id']}/retry"
    assert (await client.post(retry, headers=auth("reviewer"))).status_code == 403
    assert (await client.post(retry, headers=headers)).status_code == 202
    await drain(worker)
    assert (await read(client, headers, run_id))["status"] == "completed"


async def test_a_busy_run_defers_the_event_without_a_failure(admin: Any, start: Any, make_worker: Any) -> None:
    run_id = await start()
    admin.execute(
        "update research_runs set status = 'running', locked_by = 'other', heartbeat_at = now() where id = %s",
        (run_id,),
    )
    admin.execute(
        "insert into workflow_outbox (research_run_id, event_type, dedupe_key) values (%s, 'campaign_decided', %s)",
        (run_id, run_id),
    )
    assert await make_worker(FakeLLM()).run_once()
    event = admin.execute(
        "select status, attempts, available_at > now() as later from workflow_outbox where research_run_id = %s",
        (run_id,),
    ).fetchone()
    assert event == {"status": "pending", "attempts": 0, "later": True}


async def test_a_run_that_keeps_crashing_is_stopped(admin: Any, start: Any, make_worker: Any) -> None:
    run_id = await start()
    admin.execute(
        """update research_runs set status = 'running', heartbeat_at = null, execution_config = '{"recoveries": 5}'
           where id = %s""",
        (run_id,),
    )
    llm = FakeLLM()
    await drain(make_worker(llm))
    row = admin.execute("select status from research_runs where id = %s", (run_id,)).fetchone()
    assert (row["status"], llm.calls) == ("failed", [])


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"district": "Hyderabad"}, "outside_area"),
        ({"state": "Karnataka"}, "outside_area"),
        ({"goal": "Find solar installers, ask 98765 43210"}, "contact_info_rejected"),
        ({"goal": "short"}, "invalid_request"),
        ({"target_count": 0}, "invalid_request"),
        ({"created_by": "someone"}, "invalid_request"),
    ],
)
async def test_bad_goals_are_refused(client: httpx.AsyncClient, auth: Any, change: Any, code: str) -> None:
    response = await client.post("/api/v1/goals", json={**GOAL, **change}, headers=auth("admin"))
    assert (response.status_code, response.json()["error"]["code"]) == (422, code)


async def test_who_may_start_research(client: httpx.AsyncClient, auth: Any, start: Any) -> None:
    assert (await client.post("/api/v1/goals", json=GOAL, headers=auth("reviewer"))).status_code == 403
    assert (await client.post("/api/v1/goals", json=GOAL)).status_code == 401
    run_id, headers = await start(), auth("operations_manager")
    goal_id = (await read(client, headers, run_id))["goal_id"]
    twice = await client.post(f"/api/v1/goals/{goal_id}/run", headers=headers)
    assert (twice.status_code, twice.json()["error"]["details"]) == (409, {"run_id": run_id})
    early = await client.post(f"/api/v1/runs/{run_id}/confirm-plan", json={}, headers=headers)
    assert early.json()["error"]["code"] == "not_waiting"


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ("solar installers Hyderabad", "outside_area"),
        ("rooftop solar installer Hanamkonda", "duplicate_queries"),
        ("Warangal solar 9876543210", "contact_info_rejected"),
    ],
)
async def test_edited_plans_are_checked(
    client: httpx.AsyncClient, auth: Any, start: Any, make_worker: Any, change: str, code: str
) -> None:
    run_id, headers = await start(), auth("operations_manager")
    await drain(make_worker(FakeLLM()))
    queries = [{"query": q.query, "category": q.category} for q in query_draft().queries]
    queries.append({"query": change, "category": "solar_installer"})
    response = await client.post(f"/api/v1/runs/{run_id}/confirm-plan", json={"queries": queries}, headers=headers)
    assert (response.status_code, response.json()["error"]["code"]) == (422, code)


async def test_price_tier_depends_on_prompt_size(database: None) -> None:
    async with transaction() as session:
        small = await costs.llm_cost(session, "claude-haiku-5-5", Usage(input_tokens=100_000, output_tokens=1_000))
        large = await costs.llm_cost(session, "claude-haiku-5-5", Usage(input_tokens=100_001, output_tokens=1_000))
        cached = await costs.llm_cost(session, "claude-haiku-5-5", Usage(cache_read_tokens=100_000))
        assert (small, large) == (Decimal("0.0105"), Decimal("0.0525005"))
        assert cached == Decimal("0.001")
        assert await costs.llm_cost(session, "unknown-model", Usage(1, 1)) is None
        assert await costs.search_cost(session, "tavily", 3) == Decimal("0.024")
