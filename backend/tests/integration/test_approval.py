"""From a reviewer's decision to an open registration page."""

import asyncio
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest

from app.db import transaction
from app.services import invitations, outbox, runs
from scripts.audit_run import audit
from tests.fakes import FakeLLM, campaign_draft, proposed_offer
from tests.integration.test_discovery import get
from tests.integration.workflow import decide, drain, read


def error(reply: httpx.Response) -> tuple[int, str]:
    return reply.status_code, reply.json()["error"]["code"]


def committed(admin: Any) -> int:
    return int(admin.execute("select committed_amount n from budget_pools").fetchone()["n"])


def invitations_of(admin: Any, campaign: str) -> int:
    query = "select count(*) n from campaign_invitations where campaign_id = %s"
    return int(admin.execute(query, (campaign,)).fetchone()["n"])


# --- The whole path -----------------------------------------------------------


async def test_the_run_waits_until_every_campaign_is_decided(
    client: httpx.AsyncClient, auth: Any, check: Any, make_worker: Any, admin: Any
) -> None:
    run_id, reviewer, worker = await check(), auth("reviewer"), make_worker(FakeLLM())
    first, second = [c["id"] for c in await get(client, reviewer, f"/campaigns?run_id={run_id}")]
    before = await get(client, reviewer, f"/campaigns/{first}")
    assert (before["registration_link"], before["decisions"]) == (None, [])

    approved = await decide(client, reviewer, first, comments="Good fit")
    assert approved.status_code == 200, approved.text
    data = approved.json()["data"]
    # Approved, but the page opens only when the workflow has done its part.
    assert (data["status"], data["can_change"], data["registration_link"]) == ("approved", False, None)
    assert [(d["action"], d["comments"], d["campaign_version"]) for d in data["decisions"]] == [
        ("approved", "Good fit", 1)
    ]
    assert (float(data["committed_budget"]), committed(admin)) == (3000, 3000)
    await drain(worker)
    assert (await get(client, reviewer, f"/campaigns/{first}"))["registration_link"]["url"].startswith(
        "http://localhost:3100/join/"
    )
    run = await read(client, reviewer, run_id)
    assert (run["status"], run["awaiting"], run["report"]) == ("paused", "campaign_approval", None)

    assert (await decide(client, reviewer, second, "reject")).status_code == 200
    await drain(worker)
    run = await read(client, reviewer, run_id)
    assert (run["status"], run["awaiting"], run["metrics"]["retries"]) == ("completed", None, 0)
    assert {s["state"] for s in run["stages"]} == {"done"}
    report = run["report"]
    assert (report["campaigns"], report["offers_proposed"]) == ({"approved": 1, "rejected": 1}, 2)
    assert (float(report["budget_committed"]), report["verified"], report["checked"]) == (3000, 1, 3)
    assert sum(report["trust_distribution"].values()) == report["checked"]
    assert any("1 of the 20 partners" in text for text in report["limitations"])
    assert (invitations_of(admin, first), invitations_of(admin, second)) == (1, 0)
    async with transaction() as session:
        assert not any(dict(await audit(session, UUID(run_id))).values())


async def test_a_campaign_goes_back_and_comes_again(
    client: httpx.AsyncClient, auth: Any, make_ready: Any, admin: Any
) -> None:
    reviewer, operator, (campaign,) = auth("reviewer"), auth("operations_manager"), await make_ready()
    returned = await decide(client, reviewer, campaign, "request-revision", comments="Make the subject shorter")
    assert returned.json()["data"]["status"] == "needs_revision"
    # Nothing was decided, so there is nothing for the workflow to do.
    events = admin.execute("select count(*) n from workflow_outbox where payload ->> 'campaign_id' = %s", (campaign,))
    assert events.fetchone()["n"] == 0
    assert error(await decide(client, reviewer, campaign)) == (409, "invalid_transition")
    path = f"/api/v1/campaigns/{campaign}"
    edited = await client.patch(path, json={"version": 1, "campaign_name": "Shorter"}, headers=operator)
    assert edited.json()["data"]["version"] == 2
    assert (await client.post(f"{path}/submit", json={"version": 2}, headers=operator)).status_code == 200
    assert error(await decide(client, reviewer, campaign, version=1)) == (409, "stale_version")
    done = (await decide(client, reviewer, campaign, version=2)).json()["data"]
    assert [d["action"] for d in done["decisions"]] == ["approved", "requested_revision"]
    assert done["decisions"][1]["comments"] == "Make the subject shorter"


async def test_who_may_decide_and_when(client: httpx.AsyncClient, auth: Any, make_ready: Any, admin: Any) -> None:
    (campaign,), reviewer = await make_ready(), auth("reviewer")
    for action in ("approve", "reject", "request-revision"):
        assert error(await decide(client, auth("operations_manager"), campaign, action)) == (403, "forbidden")
        assert (await decide(client, {}, campaign, action)).status_code == 401
        assert (await decide(client, reviewer, str(uuid4()), action)).status_code == 404
    for action in ("reject", "request-revision"):
        assert error(await decide(client, reviewer, campaign, action, comments=" ")) == (422, "invalid_request")
        private = await decide(client, reviewer, campaign, action, comments="Ask 9000000001")
        assert error(private) == (422, "contact_info_rejected")
    assert (await decide(client, reviewer, campaign, "reject")).status_code == 200
    # A decision is final.
    for action in ("approve", "reject", "request-revision"):
        assert error(await decide(client, reviewer, campaign, action)) == (409, "invalid_transition")
    assert committed(admin) == 0


async def test_two_clicks_approve_once(client: httpx.AsyncClient, auth: Any, make_ready: Any, admin: Any) -> None:
    (campaign,), reviewer = await make_ready(), auth("reviewer")
    replies = await asyncio.gather(*(decide(client, reviewer, campaign) for _ in range(3)))
    assert sorted(r.status_code for r in replies) == [200, 409, 409]
    assert committed(admin) == 3000


async def test_approvals_at_the_same_time_stay_within_the_budget(
    client: httpx.AsyncClient, auth: Any, make_ready: Any, admin: Any
) -> None:
    draft = campaign_draft(offers=[proposed_offer("referral_bonus", 300, 100)])
    # From two runs, so that each of them fits on its own.
    first, second = (await make_ready(draft))[0], (await make_ready(draft))[0]
    replies = await asyncio.gather(*(decide(client, auth("reviewer"), c) for c in (first, second)))
    (refused,) = [r for r in replies if r.status_code != 200]
    assert error(refused) == (409, "budget_exceeded")
    assert committed(admin) == 30000


async def test_a_campaign_that_no_longer_passes_the_checks_is_not_approved(
    client: httpx.AsyncClient, auth: Any, make_ready: Any, admin: Any
) -> None:
    (campaign,) = await make_ready()
    # Changed without going through the app, after it was submitted.
    admin.execute(
        "update campaigns set value_proposition = 'Guaranteed projects every month' where id = %s", (campaign,)
    )
    refused = await decide(client, auth("reviewer"), campaign)
    assert error(refused) == (409, "campaign_has_problems")
    assert "Guaranteed projects" in refused.json()["error"]["message"]
    assert committed(admin) == 0


# --- When something breaks ----------------------------------------------------


async def test_approval_and_wake_up_are_saved_together(
    client: httpx.AsyncClient, auth: Any, make_ready: Any, admin: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    (campaign,) = await make_ready()

    async def broken(*_: Any, **__: Any) -> None:
        raise RuntimeError("the event could not be written")

    monkeypatch.setattr(outbox, "enqueue", broken)
    assert (await decide(client, auth("reviewer"), campaign)).status_code == 500
    stored = admin.execute("select campaign_status s from campaigns where id = %s", (campaign,)).fetchone()
    history = admin.execute("select count(*) n from approvals where campaign_id = %s", (campaign,)).fetchone()
    assert (stored["s"], history["n"], committed(admin)) == ("pending_approval", 0, 0)


async def test_a_worker_that_dies_during_activation_changes_nothing(
    client: httpx.AsyncClient, auth: Any, check: Any, make_worker: Any, admin: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_id, reviewer = await check(), auth("reviewer")
    campaign = (await get(client, reviewer, f"/campaigns?run_id={run_id}"))[0]["id"]
    await decide(client, reviewer, campaign)
    reached, activate = asyncio.Event(), invitations.activate

    async def dies_after_writing(session: Any, run: UUID) -> list[UUID]:
        await activate(session, run)
        reached.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    async def no_goodbye(*_: Any) -> None:
        """A killed process releases nothing."""

    with monkeypatch.context() as patch:
        patch.setattr(invitations, "activate", dies_after_writing)
        patch.setattr(runs, "release", no_goodbye)
        task = asyncio.create_task(make_worker(FakeLLM(), "worker-1").run_once())
        await asyncio.wait_for(reached.wait(), 10)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    assert invitations_of(admin, campaign) == 0

    # Later, another worker finds the event and the run that nobody works on.
    admin.execute("update research_runs set heartbeat_at = now() - interval '10 minutes' where id = %s", (run_id,))
    admin.execute("update workflow_outbox set locked_until = null, available_at = now() where status = 'pending'")
    await drain(make_worker(FakeLLM(), "worker-2"))
    assert invitations_of(admin, campaign) == 1
    run = await read(client, reviewer, run_id)
    assert (run["status"], run["awaiting"]) == ("paused", "campaign_approval")


async def test_the_same_event_twice_opens_one_page(
    client: httpx.AsyncClient, auth: Any, check: Any, make_worker: Any, admin: Any
) -> None:
    run_id, reviewer, worker = await check(), auth("reviewer"), make_worker(FakeLLM())
    campaign = (await get(client, reviewer, f"/campaigns?run_id={run_id}"))[0]["id"]
    await decide(client, reviewer, campaign)
    await drain(worker)
    first = (await get(client, reviewer, f"/campaigns/{campaign}"))["registration_link"]
    admin.execute("update workflow_outbox set status = 'pending' where event_type = 'campaign_decided'")
    assert await drain(worker) == 1
    assert (await get(client, reviewer, f"/campaigns/{campaign}"))["registration_link"] == first
    assert invitations_of(admin, campaign) == 1
    assert (await read(client, reviewer, run_id))["awaiting"] == "campaign_approval"


async def approval_stage(client: httpx.AsyncClient, headers: Any, run_id: str) -> str:
    run = await read(client, headers, run_id)
    return next(s["state"] for s in run["stages"] if s["key"] == "human_approval")


@pytest.mark.parametrize("ended", ["completed", "failed", "cancelled"])
async def test_a_decision_counts_after_the_run_has_ended(
    client: httpx.AsyncClient, auth: Any, make_worker: Any, make_ready: Any, admin: Any, ended: str
) -> None:
    worker, reviewer = make_worker(FakeLLM()), auth("reviewer")
    approved, rejected = await make_ready(campaign_draft(), campaign_draft(), run_status=ended)
    await decide(client, reviewer, approved)
    await drain(worker)
    data = await get(client, reviewer, f"/campaigns/{approved}")
    assert await approval_stage(client, reviewer, data["run_id"]) == "waiting"
    await decide(client, reviewer, rejected, "reject")
    await drain(worker)
    assert await approval_stage(client, reviewer, data["run_id"]) == "done"
    assert data["registration_link"] and invitations_of(admin, rejected) == 0
    run = await read(client, reviewer, data["run_id"])
    assert (run["status"], run["report"]["campaigns"]) == (ended, {"approved": 1, "rejected": 1})
    assert {e["s"] for e in admin.execute("select status s from workflow_outbox").fetchall()} == {"done"}


# --- The run while it waits ---------------------------------------------------


async def test_waiting_for_approval_does_not_block_new_research(
    client: httpx.AsyncClient, auth: Any, check: Any
) -> None:
    run_id, operator = await check(), auth("operations_manager")
    assert error(await client.post(f"/api/v1/runs/{run_id}/cancel", headers=operator)) == (409, "research_done")
    goal = (await read(client, operator, run_id))["goal_id"]
    assert (await client.post(f"/api/v1/goals/{goal}/run", headers=operator)).status_code == 202
    assert error(await client.post(f"/api/v1/goals/{goal}/run", headers=operator)) == (409, "already_running")
