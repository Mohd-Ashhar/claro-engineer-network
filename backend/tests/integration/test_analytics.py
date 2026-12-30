"""Outcomes that testers report, and what is learned from them."""

import json
from typing import Any
from uuid import uuid4

import httpx
import pytest

from app.db import transaction
from app.graph.contracts import LearningDraft, LearningPoint
from app.llm.base import LLMError
from app.services import outbox
from tests.fakes import FakeLLM, campaign_draft
from tests.integration.test_approval import error
from tests.integration.test_discovery import get
from tests.integration.workflow import decide, drain


@pytest.fixture
def approved(client: httpx.AsyncClient, auth: Any, make_ready: Any, make_worker: Any, admin: Any) -> Any:
    """New approved campaigns of one run. Outcomes of other tests are gone."""
    worker = make_worker(FakeLLM())
    admin.execute("truncate campaign_events, learning_recommendations, registrations cascade")
    admin.execute("update campaigns set campaign_status = 'rejected' where campaign_status in ('pending_approval')")
    admin.execute("update campaigns set campaign_status = 'completed' where campaign_status = 'approved'")

    async def create(count: int = 1) -> list[str]:
        ids: list[str] = await make_ready(*[campaign_draft()] * count)
        for i in ids:
            assert (await decide(client, auth("reviewer"), i)).status_code == 200
        await drain(worker)
        return ids

    return create


@pytest.fixture
def report(client: httpx.AsyncClient, auth: Any) -> Any:
    async def send(campaign: str, tester: str, event: str, role: str = "operations_manager", **more: Any) -> Any:
        body = {"tester_identifier": tester, "event_type": event, "tester_consented": True, **more}
        return await client.post(f"/api/v1/campaigns/{campaign}/events", json=body, headers=auth(role))

    return send


def point(**changes: Any) -> LearningPoint:
    values = {
        "observation": "Most testers opened the invitation, and some joined.",
        "recommendation": "Keep the referral bonus and test a shorter message.",
        "based_on": ["opened", "joined"],
    }
    return LearningPoint(**{**values, **changes})


# --- Recording ----------------------------------------------------------------


async def test_outcomes_are_counted_and_nothing_is_made_up(
    client: httpx.AsyncClient, auth: Any, approved: Any, report: Any
) -> None:
    first, second = await approved(2)
    empty = (await get(client, auth("reviewer"), f"/campaigns/{first}/analytics"))["response"]
    # No tester means no rate, not a rate of zero.
    assert (empty["testers"], empty["join_rate"], empty["confidence"]) == (0, None, None)

    await report(first, "T01", "opened")
    await report(first, "T01", "joined", offer_type="referral_bonus", comment="The bonus is clear")
    await report(first, "T02", "opened")
    await report(first, "T03", "ignored")
    await report(second, "T01", "ignored")
    data = await get(client, auth("reviewer"), f"/campaigns/{first}/analytics")
    response = data["response"]
    assert [response[k] for k in ("testers", "opened", "joined", "ignored", "join_rate")] == [3, 2, 1, 1, 33]
    assert response["confidence"] == "preliminary"
    assert [(o["offer_type"], o["named_most_important"]) for o in data["offers"]] == [("referral_bonus", 1)]
    assert data["events"][-1]["tester_identifier"] == "T01" and data["events"][-2]["comment"] == "The bonus is clear"

    overview = await get(client, auth("reviewer"), "/analytics")
    mine = {c["campaign_id"]: c["response"] for c in overview["campaigns"]}
    assert (mine[first]["join_rate"], mine[second]["join_rate"]) == (33, 0)
    # Three people took four tests. The confidence follows from the people.
    assert [overview["total"][k] for k in ("testers", "tests", "join_rate")] == [3, 4, 25]
    assert {s["segment_key"]: s["response"]["tests"] for s in overview["segments"] if s["response"]["tests"]} == {
        "established_epc": 3,
        "small_contractors": 1,
    }
    (offer,) = [o for o in overview["offers"] if o["offer_type"] == "referral_bonus"]
    assert (offer["tests"], offer["joined"], offer["join_rate"]) == (4, 1, 25)


async def test_which_outcomes_are_refused(
    client: httpx.AsyncClient, auth: Any, approved: Any, report: Any, make_ready: Any
) -> None:
    (campaign,), (waiting,) = await approved(), await make_ready()
    assert (await report(campaign, "T01", "joined")).status_code == 201
    assert error(await report(campaign, "T01", "joined")) == (409, "already_recorded")
    assert error(await report(campaign, "T01", "ignored")) == (409, "outcomes_disagree")
    assert error(await report(campaign, "Ravi", "opened")) == (422, "invalid_request")
    assert error(await report(campaign, "T02", "opened", tester_consented=False)) == (422, "invalid_request")
    assert error(await report(campaign, "T02", "opened", offer_type="joining_kit")) == (422, "offer_not_in_campaign")
    assert error(await report(campaign, "T02", "opened", comment="Call 9000000001")) == (422, "contact_info_rejected")
    assert error(await report(campaign, "T02", "opened", role="reviewer")) == (403, "forbidden")
    assert error(await report(waiting, "T02", "opened")) == (409, "campaign_not_approved")
    assert error(await report(str(uuid4()), "T02", "opened")) == (404, "not_found")


async def test_a_wrong_entry_can_be_removed(client: httpx.AsyncClient, auth: Any, approved: Any, report: Any) -> None:
    (campaign,), operator = await approved(), auth("operations_manager")
    (event,) = (await report(campaign, "T01", "joined")).json()["data"]["events"]
    path = f"/api/v1/campaigns/{campaign}/events/{event['id']}"
    assert (await client.delete(path, headers=auth("reviewer"))).status_code == 403
    assert (await client.delete(path, headers=operator)).json()["data"]["events"] == []
    assert (await client.delete(path, headers=operator)).status_code == 404


# --- Learning -----------------------------------------------------------------


@pytest.fixture
def learn(client: httpx.AsyncClient, auth: Any, make_worker: Any) -> Any:
    async def run(campaign: str, *drafts: Any) -> tuple[FakeLLM, dict[str, Any]]:
        waiting = list(drafts)
        llm = FakeLLM(LearningDraft=lambda _: waiting.pop(0) if len(waiting) > 1 else waiting[0])
        path, operator = f"/campaigns/{campaign}/recommendations", auth("operations_manager")
        asked = await client.post(f"/api/v1{path}", headers=operator)
        assert (asked.status_code, asked.json()["data"]["analysis"]) == (202, "running"), asked.text
        assert error(await client.post(f"/api/v1{path}", headers=operator)) == (409, "already_running")
        await drain(make_worker(llm))
        return llm, await get(client, operator, path)

    return run


async def test_recommendations_rest_on_recorded_outcomes(
    client: httpx.AsyncClient, auth: Any, approved: Any, report: Any, learn: Any, admin: Any, make_worker: Any
) -> None:
    (campaign, other), operator = await approved(2), auth("operations_manager")
    path = f"/api/v1/campaigns/{campaign}/recommendations"
    assert error(await client.post(path, headers=operator)) == (409, "no_outcomes")
    await report(campaign, "T01", "opened")
    await report(campaign, "T01", "joined", comment="Clear and short")
    await report(other, "T02", "ignored")
    run_id = (await get(client, operator, f"/campaigns/{campaign}"))["run_id"]
    before = admin.execute("select current_node, status from research_runs where id = %s", (run_id,)).fetchone()

    llm, found = await learn(campaign, LearningDraft(points=[point()]))
    (item,) = found["items"]
    # Code adds the figures. The model only names them.
    assert item["figures"] == {"opened": 1, "joined": 1}
    assert (item["sample_size"], item["confidence_level"]) == (1, "preliminary")
    assert (found["analysis"], found["new_outcomes"]) == ("idle", False)
    given = json.loads(llm.prompts[0].split("\n", 1)[1])
    assert given["comments_by_testers"] == ["Clear and short"]
    assert given["figures"]["join_rate_percent"] == 100
    assert given["figures"]["other_campaigns_join_rate_percent"] == 0

    # It is paid for and logged like any other call, and does not move the run.
    log = admin.execute(
        "select estimated_cost c from agent_execution_logs where research_run_id = %s"
        " and node_name = 'learning_analysis' and tool_name = 'claude'",
        (run_id,),
    ).fetchall()
    assert len(log) == 1 and log[0]["c"] > 0
    after = admin.execute("select current_node, status from research_runs where id = %s", (run_id,)).fetchone()
    assert before == after

    # Nothing new: no second payment, neither by a click nor by an event that is delivered again.
    assert error(await client.post(path, headers=operator)) == (409, "nothing_new")
    admin.execute("update workflow_outbox set status = 'pending' where event_type = 'learning_requested'")
    again = FakeLLM()
    await drain(make_worker(again))
    assert again.calls == []
    await report(campaign, "T03", "ignored")
    assert (await get(client, operator, f"/campaigns/{campaign}/recommendations"))["new_outcomes"] is True


@pytest.mark.parametrize(
    "faulty",
    [
        point(observation="Two of 3 testers joined."),
        point(based_on=["market_size"]),
        point(based_on=[]),
        point(recommendation="Offer guaranteed work to everyone."),
        point(recommendation=" "),
    ],
)
async def test_a_conclusion_that_fails_the_checks_is_sent_back(
    approved: Any, report: Any, learn: Any, faulty: LearningPoint
) -> None:
    (campaign,) = await approved()
    await report(campaign, "T01", "opened")
    llm, found = await learn(campaign, LearningDraft(points=[faulty]), LearningDraft(points=[point()]))
    assert llm.calls == ["LearningDraft", "LearningDraft"]
    assert [i["recommendation"] for i in found["items"]] == [point().recommendation]


async def test_a_failed_analysis_saves_nothing_and_says_why(
    client: httpx.AsyncClient, auth: Any, approved: Any, report: Any, learn: Any, admin: Any
) -> None:
    (campaign,) = await approved()
    await report(campaign, "T01", "opened")
    llm, found = await learn(campaign, LearningDraft(points=[point(based_on=[])]))
    assert (found["items"], found["analysis"], len(llm.calls)) == ([], "failed", 2)
    assert "did not pass the checks" in found["error"]
    # It is not repeated by itself, but a person can ask again.
    _, found = await learn(campaign, LLMError("refused", "The model declined this request."))
    assert found["error"] == "The model declined this request."
    _, found = await learn(campaign, LearningDraft(points=[point()]))
    assert (len(found["items"]), found["analysis"], found["error"]) == (1, "idle", None)


async def test_giving_up_keeps_the_reason_without_contact_details(admin: Any, make_run: Any) -> None:
    async with transaction() as session:
        await outbox.enqueue(
            session, run_id=make_run(), event_type="learning_requested", dedupe_key=str(uuid4()), payload={}
        )
    event = admin.execute("select max(id) i from workflow_outbox").fetchone()["i"]
    async with transaction() as session:
        await outbox.give_up(session, event, "Call 9000000001")
    kept = admin.execute("select status s, last_error e from workflow_outbox where id = %s", (event,)).fetchone()
    assert (kept["s"], kept["e"]) == ("dead", "Call [phone removed]")
