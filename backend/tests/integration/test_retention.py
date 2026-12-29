"""Thirty days after the review of a run, what it collected is deleted. Nothing earlier, and nothing else."""

import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest

from app.services import retention
from app.worker import Worker
from tests.fakes import FakeLLM
from tests.integration.test_approval import error
from tests.integration.test_discovery import get
from tests.integration.test_registration import form
from tests.integration.workflow import decide, drain, read

OF_THE_RUN = (
    "search_queries",
    "source_documents",
    "business_evidence",
    "verification_results",
    "research_run_businesses",
    "duplicate_candidates",
    "workflow_outbox",
)


def count(admin: Any, table: str, run_id: str) -> int:
    return int(admin.execute(f"select count(*) n from {table} where research_run_id = %s", (run_id,)).fetchone()["n"])


def rows(admin: Any, query: str, *values: Any) -> list[dict[str, Any]]:
    return list(admin.execute(query, values).fetchall())


def make_due(admin: Any, run_id: str) -> None:
    admin.execute("update research_runs set purge_after = now() - interval '1 minute' where id = %s", (run_id,))


@pytest.fixture
def worker(make_worker: Any) -> Worker:
    return make_worker(FakeLLM())  # type: ignore[no-any-return]


@pytest.fixture
def finish(client: httpx.AsyncClient, auth: Any, worker: Worker) -> Callable[..., Any]:
    """Approve every campaign of a run and let the run end. Returns the paths of the registration pages."""

    async def run(run_id: str) -> list[str]:
        reviewer, pages = auth("reviewer"), []
        for campaign in await get(client, reviewer, f"/campaigns?run_id={run_id}"):
            assert (await decide(client, reviewer, campaign["id"])).status_code == 200
            await drain(worker)
            link = (await get(client, reviewer, f"/campaigns/{campaign['id']}"))["registration_link"]["url"]
            pages.append("/api/v1/join/" + link.rsplit("/", 1)[1])
        assert (await read(client, reviewer, run_id))["status"] == "completed"
        return pages

    return run


@pytest.fixture
def review(client: httpx.AsyncClient, auth: Any) -> Callable[..., Any]:
    async def send(run_id: str, action: str = "mark-reviewed", role: str = "admin") -> httpx.Response:
        return await client.post(f"/api/v1/runs/{run_id}/{action}", headers=auth(role))

    return send


# --- Marking a run as reviewed --------------------------------------------------


async def test_only_an_admin_closes_a_run_that_has_ended(
    client: httpx.AsyncClient, check: Any, finish: Any, review: Any
) -> None:
    run_id = await check()
    for role in ("operations_manager", "reviewer"):
        assert error(await review(run_id, role=role)) == (403, "forbidden")
    assert error(await review(run_id)) == (409, "campaigns_undecided")
    assert error(await review(run_id, "undo-review")) == (409, "not_reviewed")
    await finish(run_id)

    done = (await review(run_id)).json()["data"]["review"]
    assert done["deleted_at"] is None and done["reviewed_by"].endswith("@claro.test")
    assert done["delete_after"][:10] > done["reviewed_at"][:10]
    assert error(await review(run_id)) == (409, "already_reviewed")
    assert (await review(run_id, "undo-review")).json()["data"]["review"] is None


async def test_a_run_that_is_under_way_cannot_be_closed(start: Any, review: Any, worker: Worker) -> None:
    assert error(await review(await start())) == (409, "still_active")


async def test_nothing_new_starts_from_a_reviewed_run(
    client: httpx.AsyncClient, auth: Any, make_campaign: Any, make_run: Any, review: Any, admin: Any
) -> None:
    run_id = make_run("failed")
    campaign = make_campaign(("referral_bonus", 300, 10), status="draft", run_id=run_id)
    assert (await review(run_id)).status_code == 200
    operator = auth("operations_manager")
    submitted = await client.post(f"/api/v1/campaigns/{campaign}/submit", json={"version": 1}, headers=operator)
    assert error(submitted) == (409, "run_reviewed")
    assert error(await client.post(f"/api/v1/runs/{run_id}/resume", headers=operator)) == (409, "run_reviewed")


# --- Deleting --------------------------------------------------------------------


async def test_only_what_is_due_is_deleted(
    client: httpx.AsyncClient, auth: Any, check: Any, finish: Any, review: Any, worker: Worker, admin: Any
) -> None:
    run_id, headers = await check(), auth("reviewer")
    await finish(run_id)
    before = await read(client, headers, run_id)
    assert await worker.clean_up() == []
    assert (await review(run_id)).status_code == 200
    # Reviewed today: the 30 days have only begun.
    assert await worker.clean_up() == []
    assert (await read(client, headers, run_id))["metrics"] == before["metrics"]
    make_due(admin, run_id)
    assert (await review(run_id, "undo-review")).status_code == 200
    assert await worker.clean_up() == []
    assert all(count(admin, table, run_id) for table in OF_THE_RUN if table != "duplicate_candidates")


async def test_the_data_goes_and_the_figures_stay(
    client: httpx.AsyncClient, auth: Any, check: Any, finish: Any, review: Any, worker: Worker, admin: Any
) -> None:
    admin.execute("truncate registrations cascade")
    run_id, headers = await check(), auth("reviewer")
    page, _ = await finish(run_id)
    assert (await client.post(f"{page}/register", json=form())).status_code == 201
    listed = await get(client, headers, f"/campaigns?run_id={run_id}")
    before = await read(client, headers, run_id)
    saved = "select count(*) n from langgraph.checkpoints where thread_id = %s"
    assert rows(admin, saved, run_id)[0]["n"] > 0
    await review(run_id)
    make_due(admin, run_id)

    assert await worker.clean_up() == [UUID(run_id)]
    assert {table: count(admin, table, run_id) for table in OF_THE_RUN} == dict.fromkeys(OF_THE_RUN, 0)
    for table in ("businesses", "business_locations", "business_identifiers", "business_segment_members"):
        assert rows(admin, f"select count(*) n from {table}")[0]["n"] == 0, table
    for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
        assert rows(admin, f"select count(*) n from langgraph.{table} where thread_id = %s", run_id)[0]["n"] == 0

    after = await read(client, headers, run_id)
    assert after["review"]["deleted_at"] is not None
    for kept in ("goal", "status", "metrics", "report", "plan"):
        assert after[kept] == before[kept], kept
    # What a step cost stays, what it said about businesses does not.
    logs = rows(admin, "select * from agent_execution_logs where research_run_id = %s", run_id)
    assert sum(entry["estimated_cost"] for entry in logs) > 0
    told = [e["node_name"] for e in logs if e["input_summary"] or e["output_summary"] or e["error_message"]]
    assert told == ["retention"]

    # The campaigns stay with their decisions and the size of their audience, but nobody can register any more.
    now = await get(client, headers, f"/campaigns?run_id={run_id}")
    assert [(c["audience_size"], c["committed_budget"]) for c in now] == [
        (c["audience_size"], c["proposed_budget"]) for c in listed
    ]
    detail = await get(client, headers, f"/campaigns/{now[0]['id']}")
    assert (detail["status"], detail["audience"], len(detail["decisions"])) == ("completed", [], 1)
    assert detail["data_deleted_at"] == after["review"]["deleted_at"]
    assert error(await client.get(page)) == (404, "invitation_not_found")
    assert (await client.get("/api/v1/leaderboard")).json()["data"] == []
    for table in ("registrations", "leaderboard_points"):
        assert rows(admin, f"select count(*) n from {table}")[0]["n"] == 0

    assert await worker.clean_up() == []
    assert error(await review(run_id, "undo-review")) == (409, "data_deleted")


async def test_a_business_that_another_run_found_is_kept(
    client: httpx.AsyncClient, auth: Any, check: Any, finish: Any, review: Any, worker: Worker, admin: Any
) -> None:
    first, headers = await check(), auth("reviewer")
    # The second run finds the same businesses, but no pages that prove anything about them.
    second = await check(readable=False, extra={})
    names = {b["name"] for b in await get(client, headers, f"/businesses?run_id={second}")}
    assert names
    await finish(first)
    await review(first)
    make_due(admin, first)
    latest = "select business_id, evidence_trust_score, verification_status from verification_results"
    scores = {
        r["business_id"]: (r["evidence_trust_score"], r["verification_status"])
        for r in rows(admin, f"{latest} where research_run_id = %s", second)
    }
    # As if the first run had scored them last.
    admin.execute("update businesses set evidence_trust_score = 99, verification_status = 'verified'")

    assert await worker.clean_up() == [UUID(first)]
    kept = rows(admin, "select * from businesses where merged_into_id is null")
    assert {b["canonical_name"] for b in kept} == names
    for business in kept:
        shown = (business["evidence_trust_score"], business["verification_status"])
        assert shown == scores.get(business["id"], (None, "unverified"))
    assert count(admin, "business_evidence", first) == 0 < count(admin, "business_evidence", second)
    assert {b["name"] for b in await get(client, headers, f"/businesses?run_id={second}")} == names


async def test_one_run_that_cannot_be_deleted_does_not_hold_up_the_others(
    make_run: Any, review: Any, worker: Worker, admin: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    broken, sound = make_run("completed"), make_run("completed")
    for run_id in (broken, sound):
        await review(run_id)
        make_due(admin, run_id)
    purge = retention.purge

    async def fails_once(session: Any, run_id: UUID) -> Any:
        if run_id == broken:
            raise RuntimeError("no")
        return await purge(session, run_id)

    monkeypatch.setattr(retention, "purge", fails_once)
    assert await worker.clean_up() == [sound]
    monkeypatch.setattr(retention, "purge", purge)
    assert await worker.clean_up() == [broken]


def test_saved_searches_do_not_outlive_the_data(tmp_path: Path) -> None:
    old, new, other = (tmp_path / name for name in ("old.json", "new.json", "notes.txt"))
    for path in (old, new, other):
        path.write_text("{}")
    long_ago = time.time() - 31 * 24 * 3600
    for path in (old, other):
        os.utime(path, (long_ago, long_ago))
    assert retention.delete_old_searches(tmp_path) == 1
    assert (old.exists(), new.exists(), other.exists()) == (False, True, True)
    assert retention.delete_old_searches(None) == retention.delete_old_searches(tmp_path / "missing") == 0
