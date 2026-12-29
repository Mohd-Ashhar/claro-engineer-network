"""The whole product in one story, told only through the API and the worker. Only the outside world is made up."""

from typing import Any
from uuid import UUID

import httpx

from app.db import transaction
from app.graph.contracts import LearningDraft, LearningPoint
from scripts.audit_run import audit
from tests.fakes import PAGES, FakeLLM, FakeWeb
from tests.integration.test_discovery import get
from tests.integration.test_evaluation import CONCLUSION, good_answers
from tests.integration.test_registration import form
from tests.integration.test_retention import make_due
from tests.integration.workflow import MORE, Search, confirm_plan, decide, drain, read

LEARNED = LearningDraft(
    points=[
        LearningPoint(
            observation="Some testers opened the invitation, and some joined.",
            recommendation="Keep the referral bonus and test a shorter message.",
            based_on=["opened", "joined"],
        )
    ]
)


async def test_from_a_sentence_to_engineers_and_lessons(
    client: httpx.AsyncClient, auth: Any, start: Any, make_worker: Any, admin: Any
) -> None:
    operator, reviewer, administrator = auth("operations_manager"), auth("reviewer"), auth("admin")
    admin.execute("truncate campaign_events, learning_recommendations, registrations cascade")
    admin.execute("update campaigns set campaign_status = 'completed' where campaign_status = 'approved'")
    llm = FakeLLM(LearningDraft=LEARNED)
    worker = make_worker(llm, search=Search(MORE), web=FakeWeb({**PAGES, **MORE}))

    async def post(path: str, who: dict[str, str], body: dict[str, Any] | None = None, status: int = 200) -> Any:
        reply = await client.post(f"/api/v1{path}", json=body, headers=who)
        assert reply.status_code == status, reply.text
        return reply.json().get("data")

    # A sentence becomes a plan. Nothing is searched before a person has confirmed it.
    run_id = await start()
    await drain(worker)
    planned = await read(client, operator, run_id)
    assert (planned["status"], planned["awaiting"]) == ("paused", "plan_confirmation")
    assert planned["metrics"]["sources"] == 0
    await confirm_plan(client, operator, worker, run_id)
    await drain(worker)

    # Businesses with sources and explained scores, and campaigns that wait for a person.
    researched = await read(client, operator, run_id)
    assert (researched["status"], researched["awaiting"]) == ("paused", "campaign_approval")
    businesses = await get(client, operator, f"/businesses?run_id={run_id}")
    assert businesses
    checked = [b for b in businesses if b["evidence_trust_score"] is not None]
    for business in checked:
        path = f"/businesses/{business['id']}"
        (verification,) = await get(client, operator, f"{path}/verification")
        assert sum(line["points"] for line in verification["trust_breakdown"]) == float(
            business["evidence_trust_score"]
        )
        evidence = await get(client, operator, f"{path}/evidence")
        assert evidence
        assert all(e["source_url"].startswith("https://") and e["excerpt"] for e in evidence)
    waiting = await get(client, reviewer, f"/campaigns?run_id={run_id}")
    assert len(waiting) >= 2
    assert {c["status"] for c in waiting} == {"pending_approval"}
    assert (await get(client, operator, "/budget"))["committed"] == "0.00"

    # The operator cannot approve. The reviewer sends one back, then approves it and rejects the rest.
    first, *others = [c["id"] for c in waiting]
    assert (await decide(client, operator, first)).status_code == 403
    assert (await decide(client, reviewer, first, "request-revision")).status_code == 200
    await post(f"/campaigns/{first}/submit", operator, {"version": 1})
    version = (await get(client, reviewer, f"/campaigns/{first}"))["version"]
    assert (await decide(client, reviewer, first, version=version)).status_code == 200
    for other in others:
        assert (await decide(client, reviewer, other, "reject")).status_code == 200
    await drain(worker)
    finished = await read(client, operator, run_id)
    assert finished["status"] == "completed"
    approved = await get(client, operator, f"/campaigns/{first}")
    assert (await get(client, operator, "/budget"))["committed"] == approved["budget"]["required"]

    # An invited engineer registers without an account and appears on the leaderboard under a chosen name.
    page = "/join/" + approved["registration_link"]["url"].rsplit("/", 1)[1]
    await post(f"{page}/register", {}, form(consent_given=False), status=422)
    await post(f"{page}/register", {}, form(), status=201)
    board = (await client.get("/api/v1/leaderboard")).json()["data"]
    assert [row["display_name"] for row in board] == ["SunnyOne"]
    assert "Test Person One" not in str(board)

    # What testers report is counted, and the lesson says how small the sample is.
    for tester, event in (("T01", "joined"), ("T02", "opened"), ("T03", "ignored")):
        body = {"tester_identifier": tester, "event_type": event, "tester_consented": True}
        await post(f"/campaigns/{first}/events", operator, body, status=201)
    await post(f"/campaigns/{first}/recommendations", operator, status=202)
    await drain(worker)
    (lesson,) = (await get(client, operator, f"/campaigns/{first}/recommendations"))["items"]
    assert (lesson["sample_size"], lesson["confidence_level"]) == (3, "preliminary")
    assert lesson["figures"] == {"opened": 1, "joined": 1}

    # People check the AI's work. The report repeats their answers and nothing else.
    sample = await post("/evaluations", operator, {"run_id": run_id}, status=201)
    for case in sample["cases"]:
        done = await client.put(
            f"/api/v1/evaluations/{run_id}/cases/{case['id']}", json=good_answers(case), headers=reviewer
        )
        assert done.status_code == 200, done.text
    await client.put(f"/api/v1/evaluations/{run_id}/conclusion", json=CONCLUSION, headers=reviewer)
    report = await get(client, reviewer, f"/evaluations/{run_id}/report")
    assert report["cases"] == len(sample["cases"]) == report["correct"] + report["incorrect"]

    # The stored data keeps its promises: sources, exact quotes, no contact details, limits.
    async with transaction() as session:
        assert not any(dict(await audit(session, UUID(run_id))).values())

    # Thirty days after the review only the figures and the decisions are left.
    await post(f"/runs/{run_id}/mark-reviewed", administrator)
    make_due(admin, run_id)
    await worker.clean_up()
    closed = await read(client, operator, run_id)
    assert closed["review"]["deleted_at"]
    assert closed["metrics"]["businesses"] == finished["metrics"]["businesses"] == len(businesses)
    assert await get(client, operator, "/businesses") == []
    assert (await client.get("/api/v1/leaderboard")).json()["data"] == []
    assert (await client.get(f"/api/v1{page}")).status_code == 404
    assert (await get(client, reviewer, f"/evaluations/{run_id}/report"))["correct"] == report["correct"]
