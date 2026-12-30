"""People check what the AI produced. The report exists only once they have checked all of it."""

from collections import Counter
from typing import Any
from uuid import uuid4

import httpx
import pytest

from app.config import get_settings
from app.db import transaction
from app.services import evaluation
from app.services.evaluation_rules import CRITERIA, FIELDS, QUESTIONS
from scripts.evaluation import markdown
from tests.fakes import FakeLLM
from tests.integration.test_approval import error
from tests.integration.test_discovery import get
from tests.integration.workflow import read

CONCLUSION = {
    "worst_mistake": "A district was read as the town of the office.",
    "corrective_action": "Ask for the town and the district separately.",
}


def good_answers(case: dict[str, Any]) -> dict[str, Any]:
    """Answers that a reviewer could give to a case of this kind. Made up for the tests."""
    category, content = case["category"], case["content"]
    if category == "extraction":
        has = {"places": content["places"], "services": content["services"], "website": content["website_url"]}
        values: dict[str, Any] = {f: "correct" if has.get(f, True) else "not_stated" for f in FIELDS}
    elif category == "deduplication":
        values = {"same_business": False}
    elif category == "verification":
        values = dict.fromkeys(QUESTIONS, "yes")
    elif category == "trust_scoring":
        values = {"score": 50, "status": "insufficient_evidence"}
    else:
        values = dict.fromkeys(CRITERIA, 4)
    return {"answers": {"category": category, **values}}


@pytest.fixture
def draw(client: httpx.AsyncClient, auth: Any) -> Any:
    async def request(run_id: str, role: str = "operations_manager") -> httpx.Response:
        return await client.post("/api/v1/evaluations", json={"run_id": run_id}, headers=auth(role))

    return request


async def test_cases_come_from_the_run_and_hold_no_answer_yet(
    client: httpx.AsyncClient, auth: Any, check: Any, draw: Any, admin: Any
) -> None:
    run_id = await check()
    assert error(await draw(run_id, role="reviewer")) == (403, "forbidden")
    drawn = await draw(run_id)
    assert drawn.status_code == 201, drawn.text
    data = drawn.json()["data"]
    kinds = Counter(c["category"] for c in data["cases"])
    assert set(kinds) == {"extraction", "deduplication", "verification", "trust_scoring", "campaign_quality"}
    # Two campaigns in two languages, and three businesses that were checked: fewer than wanted, and none invented.
    assert (kinds["campaign_quality"], kinds["verification"] + kinds["trust_scoring"]) == (4, 3)
    assert all(c["result"] is None and c["withheld"] is None and not c["final"] for c in data["cases"])
    by_kind = {c["category"]: c["content"] for c in data["cases"]}
    assert by_kind["extraction"]["quotes"][0]["source_url"].startswith("https://")
    assert {t["message_type"] for t in by_kind["campaign_quality"]["texts"]} == {"initial_outreach", "invitation"}
    # Nobody scores a business after reading what the AI says about it.
    scored, open_ = (
        {c["content"]["name"] for c in data["cases"] if c["category"] == kind}
        for kind in ("trust_scoring", "verification")
    )
    assert scored and open_ and not scored & open_
    assert len(data["trust_guide"]["lines"]) == 6

    assert error(await draw(run_id)) == (409, "already_drawn")
    (listed,) = [s for s in await get(client, auth("reviewer"), "/evaluations") if s["run_id"] == run_id]
    assert (listed["cases"], listed["assessed"]) == (len(data["cases"]), 0)
    stored = admin.execute("select ai_output o from ai_evaluations where evaluation_category = 'trust_scoring'")
    assert all(row["o"]["withheld"]["status"] for row in stored.fetchall())


async def test_the_ai_result_is_shown_after_the_answer_which_is_then_final(
    client: httpx.AsyncClient, auth: Any, check: Any, draw: Any
) -> None:
    run_id = await check()
    data, reviewer = (await draw(run_id)).json()["data"], auth("reviewer")
    case = next(c for c in data["cases"] if c["category"] == "trust_scoring")
    path = f"/api/v1/evaluations/{run_id}/cases/{case['id']}"

    async def answer(body: dict[str, Any]) -> httpx.Response:
        return await client.put(path, json=body, headers=reviewer)

    def shown(reply: httpx.Response) -> dict[str, Any]:
        return next(c for c in reply.json()["data"]["cases"] if c["id"] == case["id"])

    assert error(await answer({"answers": None})) == (422, "invalid_request")
    assert error(await answer({"answers": None, "notes": "Ask 9000000001"})) == (422, "contact_info_rejected")
    skipped = shown(await answer({"answers": None, "notes": "The page is gone."}))
    # Without an answer the AI's result stays hidden, so the case can still be judged later.
    assert (skipped["withheld"], skipped["final"], skipped["result"]["answers"]) == (None, False, None)
    done = shown(await answer(good_answers(case)))
    assert done["final"] and done["withheld"]["breakdown"] and done["result"]["passed"] is not None
    assert error(await answer(good_answers(case))) == (409, "answer_final")

    other = next(c for c in data["cases"] if c["category"] == "campaign_quality")
    path = f"/api/v1/evaluations/{run_id}/cases/{other['id']}"
    assert error(await answer(good_answers(case))) == (422, "wrong_category")
    for _ in range(2):  # Nothing was hidden here, so a person may think again.
        assert (await answer(good_answers(other))).status_code == 200
    path = f"/api/v1/evaluations/{run_id}/cases/{uuid4()}"
    assert (await answer(good_answers(other))).status_code == 404


async def test_the_report_waits_for_every_answer(
    client: httpx.AsyncClient, auth: Any, check: Any, draw: Any, make_run: Any
) -> None:
    run_id, reviewer = await check(), auth("reviewer")
    cases = (await draw(run_id)).json()["data"]["cases"]
    path = f"/api/v1/evaluations/{run_id}"
    for case in cases[:-1]:
        reply = await client.put(f"{path}/cases/{case['id']}", json=good_answers(case), headers=reviewer)
        assert reply.status_code == 200, reply.text
    assert error(await client.get(f"{path}/report", headers=reviewer)) == (409, "review_incomplete")
    skipped = {"answers": None, "notes": "Nobody here reads this language."}
    await client.put(f"{path}/cases/{cases[-1]['id']}", json=skipped, headers=auth("operations_manager"))
    # The figures alone are not enough: a person names the worst mistake.
    assert error(await client.get(f"{path}/report", headers=reviewer)) == (409, "conclusion_missing")
    short = {**CONCLUSION, "worst_mistake": "None"}
    assert error(await client.put(f"{path}/conclusion", json=short, headers=reviewer)) == (422, "invalid_request")
    assert (await client.put(f"{path}/conclusion", json=CONCLUSION, headers=reviewer)).status_code == 200

    report = await get(client, reviewer, f"/evaluations/{run_id}/report")
    assert (report["cases"], report["not_judged"], report["evaluators"]) == (len(cases), 1, 2)
    assert report["correct"] + report["incorrect"] == len(cases) - 1
    assert sum(c["cases"] for c in report["categories"]) == len(cases)
    assert report["worst_mistake"] == CONCLUSION["worst_mistake"]
    assert any("At least 25 are needed" in text for text in report["limitations"])
    run = await read(client, reviewer, run_id)
    assert float(report["ai_cost"]) == float(run["metrics"]["ai_cost"]) > 0
    # What a verified lead has cost: the model and the web search together.
    statuses = run["metrics"]["verification_statuses"]
    assert (report["businesses_verified"], report["businesses_usable"]) == (statuses["verified"], 2)
    spent = float(report["ai_cost"]) + float(report["search_cost"])
    assert float(report["cost_per_verified_lead"]) == pytest.approx(spent / statuses["verified"], abs=1e-4)
    assert float(report["cost_per_usable_lead"]) == pytest.approx(spent / 2, abs=1e-4)
    assert float(report["ai_cost_per_checked_business"]) == pytest.approx(float(report["ai_cost"]) / 3, abs=1e-4)
    async with transaction() as session:
        page = markdown(await evaluation.report(session, run_id))  # type: ignore[arg-type]
    assert CONCLUSION["corrective_action"] in page and f"checked {len(cases)} cases" in page

    unknown = "/api/v1/evaluations/" + str(make_run("completed"))
    assert (await client.get(unknown, headers=reviewer)).status_code == 404
    assert (await client.put(f"{unknown}/conclusion", json=CONCLUSION, headers=reviewer)).status_code == 404


async def test_cases_need_finished_research(draw: Any, make_run: Any) -> None:
    assert error(await draw(str(make_run("running")))) == (409, "not_finished")
    assert (await draw(str(uuid4()))).status_code == 404


async def test_the_result_outlives_the_data(
    client: httpx.AsyncClient, auth: Any, check: Any, draw: Any, admin: Any, make_worker: Any
) -> None:
    run_id, reviewer = await check(), auth("reviewer")
    cases = (await draw(run_id)).json()["data"]["cases"]
    path = f"/api/v1/evaluations/{run_id}"
    for case in cases:
        body = {**good_answers(case), "notes": "Zenith looks right."}
        await client.put(f"{path}/cases/{case['id']}", json=body, headers=reviewer)
    await client.put(f"{path}/conclusion", json=CONCLUSION, headers=reviewer)
    before = await get(client, reviewer, f"/evaluations/{run_id}/report")
    days = get_settings().retention_days
    admin.execute(
        "update research_runs set reviewed_at = now() - make_interval(days => %s), purge_after = now() where id = %s",
        (days, run_id),
    )
    assert await make_worker(FakeLLM()).clean_up()
    assert await get(client, reviewer, f"/evaluations/{run_id}/report") == before
    after = await get(client, reviewer, f"/evaluations/{run_id}")
    assert after["data_deleted_at"] and all(c["content"] is None for c in after["cases"])
    assert all(c["result"]["notes"] is None and c["result"]["answers"] for c in after["cases"])
    again = await client.put(f"{path}/cases/{cases[0]['id']}", json=good_answers(cases[0]), headers=reviewer)
    assert error(again) == (409, "data_deleted")
    assert error(await draw(run_id)) == (409, "data_deleted")
