"""From scored businesses to campaigns that wait for a person."""

import asyncio
import json
from collections.abc import Callable
from typing import Any
from uuid import UUID

import httpx
import pytest

from app.db import transaction
from app.llm.base import LLMError
from app.services import segmentation
from app.services.campaign_rules import Audience, campaign_rules
from scripts.audit_run import audit
from tests.fakes import PAGES, FakeLLM, FakeWeb, campaign_draft, campaign_for, offer_plan, proposed_offer
from tests.integration.test_discovery import get
from tests.integration.workflow import MORE, Search, confirm_plan, drain, read

NOTE, OPT_OUT = campaign_rules().standard_note, campaign_rules().opt_out


@pytest.fixture
def campaigns_of(client: httpx.AsyncClient, auth: Any, check: Any, admin: Any) -> Callable[..., Any]:
    """Run the research and return its campaigns by group. Each draft names what differs from a sound campaign."""

    async def run(*drafts: dict[str, Any], replies: dict[str, Any] | None = None, **changes: Any) -> dict[str, Any]:
        waiting = [*drafts] or [{}]

        def write(prompt: str) -> Any:
            return campaign_for(prompt, **(waiting.pop(0) if len(waiting) > 1 else waiting[0]))

        run_id = await check(replies={"CampaignDraft": write, **(replies or {})}, **changes)
        headers = auth("reviewer")
        listed = await get(client, headers, f"/campaigns?run_id={run_id}")
        return {c["segment_key"]: await get(client, headers, f"/campaigns/{c['id']}") for c in listed}

    return run


@pytest.fixture
def send(client: httpx.AsyncClient, auth: Any) -> Callable[..., Any]:
    async def request(
        campaign: dict[str, Any], body: dict[str, Any], *, role: str = "operations_manager", action: str = ""
    ) -> tuple[int, Any]:
        method = client.post if action else client.patch
        if action != "/validate-offer":
            body = {"version": campaign["version"], **body}
        reply = await method(f"/api/v1/campaigns/{campaign['id']}{action}", json=body, headers=auth(role))
        found = reply.json()
        return reply.status_code, found["data"] if found["success"] else found["error"]

    return request


def offer(kind: str = "joining_kit", reward: int = 500, people: int = 20) -> dict[str, Any]:
    return {
        "offer_type": kind,
        "offer_description": "Handed over once the registration is confirmed.",
        "reward_per_engineer": reward,
        "target_participants": people,
        "eligibility_conditions": ["Works in Warangal or Hanamkonda district"],
    }


def english(campaign: dict[str, Any], **changes: Any) -> dict[str, Any]:
    kept = ("language", "message_type", "message_body", "follow_up_body")
    (first,) = [m for m in campaign["messages"] if (m["language"], m["message_type"]) == ("en", "initial_outreach")]
    return {**{k: first[k] for k in kept}, **changes}


def codes(problems: list[dict[str, str]]) -> list[str]:
    return [p["code"] for p in problems]


# --- The workflow -------------------------------------------------------------


async def test_two_groups_get_campaigns_in_both_languages(
    client: httpx.AsyncClient, auth: Any, check: Any, admin: Any
) -> None:
    run_id, headers = await check(), auth("reviewer")
    run = await read(client, headers, run_id)
    assert (run["status"], run["awaiting"], run["error_message"]) == ("paused", "campaign_approval", None)
    listed = await get(client, headers, f"/campaigns?run_id={run_id}")
    assert {(c["segment_key"], c["audience_size"], c["status"], c["open_problems"]) for c in listed} == {
        ("small_contractors", 1, "pending_approval", 0),
        ("independent_engineering", 1, "pending_approval", 0),
    }
    audiences = {}
    for item in listed:
        campaign = await get(client, headers, f"/campaigns/{item['id']}")
        assert {(m["language"], m["message_type"]) for m in campaign["messages"]} == {
            (language, kind) for language in ("en", "te") for kind in ("initial_outreach", "invitation")
        }
        assert all(NOTE[m["language"]] in m["message_body"] and m["generated_by_ai"] for m in campaign["messages"])
        # Whatever is sent says how to stop it. The text on the registration page is not sent.
        for m in campaign["messages"]:
            sent = m["message_type"] == "initial_outreach"
            assert (OPT_OUT[m["language"]] in m["message_body"]) is sent
            assert not sent or OPT_OUT[m["language"]] in m["follow_up_body"]
        planned = {"small_contractors": "referral_bonus", "independent_engineering": "joining_kit"}
        assert [(o["offer_type"], float(o["total_allocated_budget"])) for o in campaign["offers"]] == [
            (planned[item["segment_key"]], 3000)
        ]
        assert (float(campaign["proposed_budget"]), float(campaign["budget"]["remaining_after"])) == (3000, 47000)
        assert float(campaign["budget"]["others_awaiting"]) >= 3000
        assert campaign["rationale"] and campaign["audience"][0]["fit_reason"]
        audiences[item["segment_key"]] = {(m["name"], m["verification_status"]) for m in campaign["audience"]}
    # The firm with too little evidence is in no group.
    assert audiences == {
        "small_contractors": {("Zenith Pumps", "verified")},
        "independent_engineering": {("Orbit Solar Energies", "partially_verified")},
    }
    summary = next(s["summary"] for s in run["stages"] if s["key"] == "offer_validator")
    assert (summary["campaigns"], summary["awaiting_approval"], summary["with_open_problems"]) == (2, 2, 0)
    # The model may write a campaign, never approve one.
    decided = "select count(*) n from approvals a join campaigns c on c.id = a.campaign_id where c.research_run_id = %s"
    assert admin.execute(decided, (run_id,)).fetchone()["n"] == 0
    assert admin.execute("select committed_amount n from budget_pools").fetchone()["n"] == 0
    async with transaction() as session:
        assert not any(dict(await audit(session, UUID(run_id))).values())


async def test_the_model_sees_counts_but_no_business(
    client: httpx.AsyncClient, auth: Any, start: Any, make_worker: Any
) -> None:
    llm, run_id = FakeLLM(), await start(languages=["en"])
    worker = make_worker(llm)
    await confirm_plan(client, auth("admin"), worker, run_id)
    await drain(worker)
    asked = [p for p in llm.prompts if p.startswith("Write the campaign")]
    assert asked and not any(name in p for p in asked for name in ("Zenith", "Orbit", "http"))
    # What was found about their work, in the words of the score, covers every business of the group.
    for group in (json.loads(p.split("\n", 1)[1])["group"] for p in asked):
        assert sum(group["work_stated_by_sources"].values()) == group["businesses"] > 0
        assert all("Nothing was found" in k or "Sources state" in k for k in group["work_stated_by_sources"])
    # Not offered, because it is switched off.
    (planning,) = [p for p in llm.prompts if p.startswith("Choose the offers")]
    assert "joining_kit" in planning and not any(w in planning for w in ("faster_payment", "Zenith", "Orbit", "http"))
    assert '"budget_for_this_campaign": 25000' in asked[0] or len(asked) == 1
    assert '"English"' in asked[0] and '"Telugu"' not in asked[0]


async def test_a_faulty_draft_is_sent_back_once(campaigns_of: Any) -> None:
    found = await campaigns_of({"reward": 1200}, {"campaign_name": "Corrected"})
    assert {c["status"] for c in found.values()} == {"pending_approval"}
    assert "Corrected" in {c["campaign_name"] for c in found.values()}


async def test_a_made_up_year_is_sent_back(campaigns_of: Any) -> None:
    found = await campaigns_of({"campaign_name": "Partner Network 2024"}, {})
    assert not any("2024" in c["campaign_name"] for c in found.values())


async def test_offers_over_the_limit_are_never_saved(client: httpx.AsyncClient, campaigns_of: Any, send: Any) -> None:
    campaign = (await campaigns_of({"reward": 1200}))["small_contractors"]
    assert (campaign["status"], campaign["offers"], float(campaign["proposed_budget"])) == ("draft", [], 0)
    # The message quotes ₹300, which no longer matches any offer.
    assert codes(campaign["problems"])[0] == "offers_refused"
    assert "Referral bonus costs ₹1,200 per engineer. The limit is ₹1,000." in campaign["problems"][0]["message"]
    assert (await send(campaign, {}, action="/submit"))[1]["code"] == "campaign_has_problems"

    status, changed = await send(campaign, {"offers": [offer("referral_bonus", 300, 10)]})
    assert (status, changed["problems"], changed["version"]) == (200, [], 2)
    status, submitted = await send(changed, {}, action="/submit")
    assert (status, submitted["status"]) == (200, "pending_approval")
    assert (await send(submitted, {}, action="/submit"))[1]["code"] == "invalid_transition"


async def test_a_campaign_over_its_share_of_the_budget_is_not_saved(campaigns_of: Any) -> None:
    # Two groups: ₹25,000 each. Each figure alone is below every limit.
    found = await campaigns_of({"reward": 900, "people": 50})
    assert {c["status"] for c in found.values()} == {"draft"}
    assert all("Only ₹25,000 is available" in c["problems"][0]["message"] for c in found.values())


async def test_a_promise_in_telugu_keeps_the_campaign_a_draft(campaigns_of: Any) -> None:
    telugu = campaign_draft().telugu
    assert telugu
    telugu.follow_up = "హామీ ఉన్న ఆదాయం పొందండి: {link}"
    campaign = (await campaigns_of({"telugu": telugu}))["small_contractors"]
    assert (campaign["status"], codes(campaign["problems"])) == ("draft", ["promise"])
    assert campaign["problems"][0]["message"].startswith("The Telugu follow-up")


async def test_invented_contact_details_are_removed_before_saving(campaigns_of: Any, admin: Any) -> None:
    text = campaign_draft().english
    assert text
    text.first_message = "Claro Energy invites you. Call 9000000001 or register: {link}"
    campaign = (await campaigns_of({"english": text}))["small_contractors"]
    assert "[phone removed]" in english(campaign)["message_body"]
    assert (campaign["status"], codes(campaign["problems"])) == ("draft", ["placeholder"])


async def test_no_proven_business_means_no_campaign(
    client: httpx.AsyncClient, auth: Any, check: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    strict = campaign_rules().model_copy(update={"audience": Audience(statuses=[], coverage=[])})
    monkeypatch.setattr(segmentation, "campaign_rules", lambda: strict)
    run_id, headers = await check(), auth("admin")
    run = await read(client, headers, run_id)
    summary = next(s["summary"] for s in run["stages"] if s["key"] == "business_segmentation")
    assert (run["status"], summary["groups"]) == ("completed", 0)
    assert await get(client, headers, f"/campaigns?run_id={run_id}") == []


async def test_only_the_missing_campaign_is_written_after_a_failure(
    client: httpx.AsyncClient, auth: Any, start: Any, make_worker: Any
) -> None:
    refusal = LLMError("refused", "The model declined this request.")
    replies = [lambda prompt: campaign_for(prompt, campaign_name="First"), lambda _: refusal]
    llm = FakeLLM(CampaignDraft=lambda p: replies.pop(0)(p) if replies else campaign_for(p, campaign_name="Second"))
    headers, run_id = auth("admin"), await start()
    worker = make_worker(llm, search=Search(MORE), web=FakeWeb({**PAGES, **MORE}))
    await confirm_plan(client, headers, worker, run_id)
    await drain(worker)
    run = await read(client, headers, run_id)
    assert (run["status"], run["error_message"]) == (
        "failed",
        "1 of 2 campaigns could not be written. The model declined this request.",
    )
    await client.post(f"/api/v1/runs/{run_id}/resume", headers=headers)
    await drain(worker)
    assert (await read(client, headers, run_id))["status"] == "paused"
    names = [c["campaign_name"] for c in await get(client, headers, f"/campaigns?run_id={run_id}")]
    assert sorted(names) == ["First", "Second"]
    # The offers were chosen once and stay as they are.
    assert (llm.calls.count("CampaignDraft"), llm.calls.count("OfferPlan")) == (3, 1)


async def test_no_two_groups_get_the_same_main_offer(campaigns_of: Any) -> None:
    same_for_all = offer_plan(small_contractors="referral_bonus", independent_engineering="referral_bonus")
    found = await campaigns_of(replies={"OfferPlan": same_for_all})
    offers = {key: [o["offer_type"] for o in c["offers"]] for key, c in found.items()}
    assert sorted(offers.values()) == [["joining_kit"], ["referral_bonus"]]
    assert {c["status"] for c in found.values()} == {"pending_approval"}


async def test_offers_are_chosen_without_the_model_if_it_fails(campaigns_of: Any) -> None:
    found = await campaigns_of(replies={"OfferPlan": LLMError("refused", "The model declined this request.")})
    offers = {key: [o["offer_type"] for o in c["offers"]] for key, c in found.items()}
    assert offers == {"small_contractors": ["joining_kit"], "independent_engineering": ["onboarding_assistance"]}


async def test_the_writer_cannot_change_the_offers(campaigns_of: Any) -> None:
    campaign = (await campaigns_of({"offers": [proposed_offer("training_support")]}))["small_contractors"]
    assert (campaign["status"], campaign["offers"]) == ("draft", [])
    assert codes(campaign["problems"])[0] == "offers_refused"
    assert "exactly these: Referral bonus" in campaign["problems"][0]["message"]


# --- Changes by people --------------------------------------------------------


async def test_what_a_person_changes(campaigns_of: Any, send: Any) -> None:
    campaign = (await campaigns_of())["small_contractors"]
    status, changed = await send(
        campaign,
        {
            "campaign_name": "  Rooftop   partners ",
            "messages": [english(campaign, follow_up_body=f"Still interested? {{link}}\n{OPT_OUT['en']}")],
            "offers": [offer("referral_bonus", 300, 20), offer("joining_kit", 700, 20)],
        },
    )
    assert (status, changed["version"], changed["status"]) == (200, 2, "pending_approval")
    assert changed["campaign_name"] == "Rooftop partners"
    assert english(changed)["follow_up_body"].startswith("Still interested?")
    by_person = {(m["language"], m["message_type"]) for m in changed["messages"] if not m["generated_by_ai"]}
    assert by_person == {("en", "initial_outreach")}
    budget = changed["budget"]
    assert (float(budget["required"]), float(budget["reward_per_engineer"])) == (20000, 1000)
    assert changed["problems"] == []


async def test_a_message_without_a_way_to_stop_it_blocks_the_campaign(campaigns_of: Any, send: Any) -> None:
    campaign = (await campaigns_of())["small_contractors"]
    body = english(campaign)["message_body"].replace(OPT_OUT["en"], "")
    _, changed = await send(campaign, {"messages": [english(campaign, message_body=body)]})
    assert codes(changed["problems"]) == ["opt_out_missing"]


async def test_a_change_that_breaks_the_wording_is_saved_but_blocks(campaigns_of: Any, send: Any) -> None:
    campaign = (await campaigns_of())["small_contractors"]
    body = english(campaign)["message_body"].replace(
        "Claro Energy invites", "Guaranteed projects! Claro Energy invites"
    )
    status, changed = await send(campaign, {"messages": [english(campaign, message_body=body)]})
    assert (status, codes(changed["problems"]), changed["open_problems"]) == (200, ["promise"], 1)
    # A cash offer that changes makes the amounts in the messages wrong.
    status, changed = await send(changed, {"offers": [offer("referral_bonus", 250, 10)]})
    assert (status, set(codes(changed["problems"]))) == (200, {"promise", "amount_not_offered"})


@pytest.mark.parametrize(
    ("offers", "code"),
    [
        ([offer("joining_kit", 600), offer("referral_bonus", 600)], "reward_limit_exceeded"),
        ([offer("joining_kit", 1001, 1)], "reward_limit_exceeded"),
        ([offer("joining_kit", 1000, 51)], "budget_exceeded"),
        ([offer("faster_payment", 100)], "offer_not_allowed"),
        ([offer("joining_kit", 0)], "reward_missing"),
        ([], "offer_missing"),
    ],
)
async def test_offers_that_break_a_rule_are_refused(
    campaigns_of: Any, send: Any, client: httpx.AsyncClient, auth: Any, offers: list[Any], code: str
) -> None:
    campaign = (await campaigns_of(extra={}))["independent_engineering"]
    status, error = await send(campaign, {"campaign_name": "Not saved", "offers": offers})
    assert (status, error["code"], codes(error["details"])) == (422, "offers_invalid", [code])
    unchanged = await get(client, auth("reviewer"), f"/campaigns/{campaign['id']}")
    assert unchanged == campaign


async def test_who_may_change_a_campaign(campaigns_of: Any, send: Any, client: httpx.AsyncClient) -> None:
    campaign = (await campaigns_of())["small_contractors"]
    assert (await send(campaign, {"campaign_name": "x"}, role="reviewer"))[0] == 403
    assert (await send(campaign, {}, role="reviewer", action="/submit"))[0] == 403
    assert (await client.patch(f"/api/v1/campaigns/{campaign['id']}", json={"version": 1})).status_code == 401
    # Nobody can set these through the API.
    for forbidden in ({"campaign_status": "approved"}, {"committed_budget": 1}, {"problems": []}, {"rationale": "x"}):
        assert (await send(campaign, forbidden))[0] == 422
    assert (await send(campaign, {"campaign_name": "Call 9000000001"}))[1]["code"] == "contact_info_rejected"


async def test_two_people_cannot_overwrite_each_other(campaigns_of: Any, send: Any) -> None:
    campaign = (await campaigns_of())["small_contractors"]
    results = await asyncio.gather(*(send(campaign, {"campaign_name": name}) for name in ("Mine", "Yours")))
    assert sorted(status for status, _ in results) == [200, 409]
    assert next(e["code"] for status, e in results if status == 409) == "stale_version"


async def test_an_approved_campaign_is_locked(campaigns_of: Any, send: Any, admin: Any, make_user: Any) -> None:
    campaign = (await campaigns_of())["small_contractors"]
    admin.execute("select commit_campaign_budget(%s, %s, 1)", (campaign["id"], make_user("reviewer")))
    assert (await send(campaign, {"campaign_name": "x"}))[1]["code"] == "campaign_locked"
    assert (await send(campaign, {}, action="/submit"))[1]["code"] == "campaign_locked"


async def test_figures_can_be_checked_without_saving(campaigns_of: Any, send: Any) -> None:
    campaign = (await campaigns_of())["small_contractors"]
    figures = {"reward_per_engineer": 500, "target_participants": 20}

    async def ask(**more: Any) -> Any:
        status, found = await send(campaign, {**figures, **more}, action="/validate-offer", role="reviewer")
        assert status == 200
        return found

    alone = await ask(other_offers=[])
    assert (alone["valid"], float(alone["required_budget"]), float(alone["remaining_budget"])) == (True, 10000, 40000)
    # Together with the stored referral bonus of ₹300 for 10 engineers.
    assert float((await ask())["required_budget"]) == 13000
    too_much = await ask(reward_per_engineer=701)
    assert (too_much["valid"], codes(too_much["problems"])) == (False, ["reward_limit_exceeded"])
    assert float((await ask(offer_type="referral_bonus"))["required_budget"]) == 10000  # Replaces the stored one.


# --- When businesses change ---------------------------------------------------


async def test_a_joined_record_keeps_its_place_in_the_audience(
    client: httpx.AsyncClient, auth: Any, campaigns_of: Any
) -> None:
    campaign, headers = (await campaigns_of())["independent_engineering"], auth("reviewer")
    (pair,) = await get(client, headers, f"/runs/{campaign['run_id']}/duplicates")
    done = await client.post(f"/api/v1/duplicates/{pair['id']}/resolve", json={"same_business": True}, headers=headers)
    assert done.status_code == 200, done.text
    after = await get(client, headers, f"/campaigns/{campaign['id']}")
    assert [(m["name"], m["still_qualifies"]) for m in after["audience"]] == [("Orbit Solar Energies", True)]


async def test_a_business_that_no_longer_qualifies_is_marked(
    client: httpx.AsyncClient, auth: Any, campaigns_of: Any, admin: Any
) -> None:
    campaign = (await campaigns_of())["small_contractors"]
    admin.execute("update verification_results set verification_status = 'needs_review'")
    after = await get(client, auth("reviewer"), f"/campaigns/{campaign['id']}")
    assert [m["still_qualifies"] for m in after["audience"]] == [False]
