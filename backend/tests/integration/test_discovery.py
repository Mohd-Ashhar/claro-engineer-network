"""Confirmed plan to stored businesses, with made-up search results, pages and registers."""

import asyncio
import random
from collections.abc import Sequence
from dataclasses import replace
from typing import Any
from uuid import UUID

import httpx
import pytest

from app.db import transaction
from app.graph.contracts import BusinessOnPage, PageReading, PlaceOnPage
from app.graph.nodes import source_extractor
from app.llm.base import LLMError
from app.services import runs
from app.services.redaction import RedactedDocument, clean
from app.sources.search import SearchError, SearchResults
from scripts.audit_run import audit
from tests.fakes import PAGES, FakeLLM, FakeSearch, FakeWeb, register_list
from tests.integration.workflow import confirm_plan, drain, read


@pytest.fixture
def discover(client: httpx.AsyncClient, auth: Any, start: Any, make_worker: Any) -> Any:
    async def run(
        llm: FakeLLM | None = None, pages: dict[str, str] | None = None, search: FakeSearch | None = None
    ) -> str:
        worker = make_worker(llm or FakeLLM(), search=search or FakeSearch(pages), web=FakeWeb(pages))
        run_id = await start()
        await confirm_plan(client, auth("admin"), worker, run_id)
        await drain(worker)
        return str(run_id)

    return run


async def get(client: httpx.AsyncClient, headers: Any, path: str) -> Any:
    response = await client.get(f"/api/v1{path}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def test_searches_that_find_the_same_pages_do_not_block_each_other(discover: Any, admin: Any) -> None:
    class EveryOrder(FakeSearch):
        async def search(self, query: str) -> SearchResults:
            found = await super().search(query)
            return SearchResults(found.hits[:: 1 if len(self.queries) % 2 else -1], credits=0)

    pages = {**PAGES, **{f"https://busy{n}.example/": f"Page {n}\nNothing" for n in range(60)}}
    run_id = await discover(pages=pages, search=EveryOrder(pages))
    failed = (
        "select count(*) n from agent_execution_logs"
        " where research_run_id = %s and node_name = 'web_search' and execution_status = 'failed'"
    )
    assert admin.execute(failed, (run_id,)).fetchone()["n"] == 0


async def test_a_plan_becomes_businesses_with_sources(
    client: httpx.AsyncClient, auth: Any, admin: Any, discover: Any
) -> None:
    run_id, headers = await discover(), auth("reviewer")
    run = await read(client, headers, run_id)
    assert (run["status"], run["error_message"]) == ("paused", None)
    *done, approval, activation, summary = [s["state"] for s in run["stages"]]
    assert set(done) == {"done"}
    assert (approval, activation, summary) == ("waiting", "pending", "pending")
    metrics = run["metrics"]
    # The register entry and the website of Orbit Solar share a name and an address, so they are one business.
    assert (metrics["duplicates_merged"], metrics["duplicates_undecided"]) == (1, 1)
    assert (metrics["businesses"], metrics["businesses_at_least"]) == (4, 3)

    found = {b["name"]: b for b in await get(client, headers, f"/businesses?run_id={run_id}&sort=name")}
    assert sorted(found) == ["Kazipet Sun Works", "Orbit Solar", "Orbit Solar Energies", "Zenith Pumps"]
    orbit = await get(client, headers, f"/businesses/{found['Orbit Solar Energies']['id']}")
    assert (orbit["area_match"], orbit["merged_names"]) == ("based_in", ["Orbit Solar"])
    assert {(i["identifier_type"], i["value"]) for i in orbit["identifiers"]} == {
        ("tgredco_registration", "TSRE990001"),
        ("web_domain", "orbitsolar.example"),
    }
    assert {x["location_type"] for x in orbit["locations"]} == {"registered_office", "unknown"}

    evidence = await get(client, headers, f"/businesses/{orbit['id']}/evidence")
    assert {(e["authenticity"], e["freshness"]) for e in evidence} == {
        ("official", "under_1_year"),
        ("first_party", "undated"),
    }
    assert all(e["source_url"].startswith("https://") for e in evidence)

    async with transaction() as session:
        checks = dict(await audit(session, UUID(run_id)))
    assert len(checks) == 15 and not any(checks.values()), checks


async def test_the_audit_notices_broken_promises(admin: Any, discover: Any, make_user: Any) -> None:
    run_id = await discover()
    campaign = admin.execute("select id from campaigns where research_run_id = %s", (run_id,)).fetchone()["id"]
    admin.execute("update campaigns set campaign_angle = 'Guaranteed projects' where id = %s", (campaign,))
    # Approved behind the application's back: the budget is committed, but nobody's decision is recorded.
    admin.execute("select commit_campaign_budget(%s, %s, 1)", (campaign, make_user("reviewer")))
    admin.execute("alter table campaign_offers disable trigger campaign_offers_lock")
    admin.execute("update campaign_offers set reward_per_engineer = 1, total_allocated_budget = target_participants")
    admin.execute("alter table campaign_offers enable trigger campaign_offers_lock")
    admin.execute("update verification_results set verification_status = 'insufficient_evidence'")
    admin.execute("update business_evidence set evidence_excerpt = 'made up', claim_value = '{}'")
    admin.execute("update businesses set canonical_name = 'Write to a [at] b.in' where merged_into_id is null")
    admin.execute("update verification_results set evidence_trust_score = 100")
    admin.execute("update research_runs set status = 'failed'")
    # The database refuses all of this. Only an owner who switches the rules off can do it.
    campaign = admin.execute("select id from campaigns where research_run_id = %s limit 1", (run_id,)).fetchone()["id"]
    admin.execute("set session_replication_role = replica")
    admin.execute("insert into campaign_invitations (campaign_id, token_hash) values (%s, 'x')", (campaign,))
    admin.execute(
        "insert into registrations (campaign_id, submission_id, full_name, display_name, member_type, district, state,"
        " years_experience, solar_experience, consent_given, consent_version) values"
        " (%s, gen_random_uuid(), 'Test Person', 'None', 'engineer', 'Warangal', 'Telangana', 1, true, true, 'v1')",
        (campaign,),
    )
    admin.execute(
        "insert into learning_recommendations (campaign_id, recommendation, supporting_metrics, sample_size,"
        " confidence_level) values (%s, 'Do more', '{}', 1, 'preliminary')",
        (campaign,),
    )
    admin.execute("set session_replication_role = default")
    async with transaction() as session:
        checks = await audit(session, UUID(run_id))
    assert [name for name, broken in checks if not broken] == [
        "Every quote links to a web page",
        "No business was merged on one signal alone",
        "Every point rests on proven evidence about that business",
    ]


async def test_a_later_source_can_say_more_about_a_known_business(
    client: httpx.AsyncClient, auth: Any, discover: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def services() -> list[str]:
        (zenith,) = await get(client, auth("reviewer"), "/businesses?search=Zenith")
        return list((await get(client, auth("reviewer"), f"/businesses/{zenith['id']}"))["services"])

    await discover()
    assert await services() == []
    listed = replace(register_list(b""), category="Rooftop solar installation")
    monkeypatch.setattr(source_extractor, "parse_register", lambda _: listed)
    await discover()
    assert await services() == ["rooftop_installation"]


async def test_filters_and_sources(client: httpx.AsyncClient, auth: Any, discover: Any) -> None:
    run_id, headers = await discover(), auth("reviewer")

    async def names(query: str) -> list[str]:
        return [b["name"] for b in await get(client, headers, f"/businesses?sort=name&{query}")]

    assert await names("area_match=serves") == ["Kazipet Sun Works", "Orbit Solar"]
    assert await names("district=Hanamkonda") == ["Orbit Solar Energies"]
    assert await names("search=ORBIT") == ["Orbit Solar", "Orbit Solar Energies"]
    assert await names("search=%25") == []  # Typed text is not a pattern.
    assert await names("min_trust_score=75") == ["Orbit Solar Energies"]
    assert await names("min_trust_score=99") == []
    assert await names("verification_status=unverified") == ["Orbit Solar"]  # Waits for a decision on a duplicate.
    assert await names("page=2&limit=3") == ["Zenith Pumps"]
    assert (await client.get("/api/v1/businesses")).status_code == 401

    sources = await get(client, headers, f"/runs/{run_id}/sources")
    by_url = {s["source_url"]: s for s in sources}
    assert by_url["https://broken.example/"]["access_mode"] == "search_snippet"
    assert by_url["https://broken.example/"]["extraction_status"] == "failed"
    assert by_url["https://faraway.example/"]["extraction_status"] == "no_business"
    assert len(await get(client, headers, f"/runs/{run_id}/sources?status=extracted")) >= 3


async def test_one_business_in_two_runs_is_stored_once(
    client: httpx.AsyncClient, auth: Any, admin: Any, discover: Any
) -> None:
    def rows(table: str) -> int:
        return int(admin.execute(f"select count(*) n from {table}").fetchone()["n"])

    first = await discover()
    before = [rows(t) for t in ("businesses", "business_locations", "business_identifiers", "duplicate_candidates")]
    second, headers = await discover(), auth("reviewer")
    after = [rows(t) for t in ("businesses", "business_locations", "business_identifiers", "duplicate_candidates")]
    assert after == before

    run = await read(client, headers, second)
    assert (run["metrics"]["businesses"], run["metrics"]["duplicates_merged"]) == (4, 0)
    (orbit,) = await get(client, headers, "/businesses?search=orbit solar energies")
    seen = (await get(client, headers, f"/businesses/{orbit['id']}"))["runs"]
    assert [(r["run_id"], r["is_new"]) for r in seen] == [(second, False), (first, True)]


async def test_no_contact_details_are_stored_anywhere(admin: Any, discover: Any) -> None:
    llm = FakeLLM()
    run_id = await discover(llm)
    assert "[phone removed]" in str(llm.documents)
    tables = [
        r["name"]
        for r in admin.execute(
            """select table_schema || '.' || table_name as name from information_schema.tables
               where table_schema in ('public', 'langgraph') and table_type = 'BASE TABLE' and table_name <> 'users'"""
        )
    ]
    assert {"public.source_documents", "public.agent_execution_logs", "langgraph.checkpoint_blobs"} <= set(tables)
    # Random identifiers are left out: now and then their digits look like a phone number.
    row = "regexp_replace(to_jsonb(t)::text, '[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}', '', 'g')"
    for table in tables:
        found = admin.execute(f"select count(*) n from {table} t where contains_contact_info({row})").fetchone()
        assert found["n"] == 0, table
    # Checkpoints are stored as bytes, which the search above cannot read.
    saved = [
        bytes(r["blob"])
        for table in ("langgraph.checkpoint_blobs", "langgraph.checkpoint_writes")
        for r in admin.execute(f"select blob from {table} where thread_id = %s and blob is not null", (run_id,))
    ]
    text = b"".join(saved).decode("latin-1")
    assert "Warangal" in text
    assert "9000000001" not in text and "info@" not in text and "We fit rooftop" not in text


async def test_what_the_database_rejects_the_redactor_removes(admin: Any) -> None:
    rng = random.Random(7)
    texts = [
        "x_9876543210_",
        "(+91) 98765-43210",
        "0 98765 43210",
        "a.b+c@mail.co.in",
        "91-98765.43210",
        "+91.9876543210",
    ]
    for _ in range(3000):
        digits = str(rng.randint(6, 9)) + "".join(rng.choices("0123456789", k=9))
        split = f"{digits[:5]}{rng.choice(['', ' ', '.', '-'])}{digits[5:]}"
        before, after = (rng.choice(["", " ", "_", "(", ":", "/", "-", ".", ","]) for _ in range(2))
        texts.append(f"call{before}{rng.choice(['', '0', '91', '+91', '+91 ', '91-'])}{split}{after}now")
    left = admin.execute(
        "select t from unnest(%s::text[]) t where contains_contact_info(t) limit 5", ([clean(t) for t in texts],)
    ).fetchall()
    assert left == []


async def test_weak_matches_wait_for_a_person(client: httpx.AsyncClient, auth: Any, discover: Any) -> None:
    site = "https://alpha.example/"
    page = "{0}\nNAME: {0}\nWe fit rooftop solar plants\nOur office: Main Road, Warangal"
    await discover(pages={site: page.format("Alpha Suryan")})
    run_id, headers = await discover(pages={site: page.format("Beta Kiran")}), auth("operations_manager")
    (doubt,) = await get(client, headers, f"/runs/{run_id}/duplicates")
    assert doubt["rule"] == "same_domain_only"
    assert {doubt["left"]["name"], doubt["right"]["name"]} == {"Alpha Suryan", "Beta Kiran"}
    listed = await get(client, headers, "/businesses?search=a&sort=name")
    assert {b["name"]: b["possible_duplicate"] for b in listed if b["website_url"]} == {
        "Alpha Suryan": True,
        "Beta Kiran": True,
    }


@pytest.mark.parametrize("same", [True, False])
async def test_a_person_decides_on_a_pair(client: httpx.AsyncClient, auth: Any, discover: Any, same: bool) -> None:
    run_id, headers = await discover(), auth("operations_manager")
    (doubt,) = await get(client, headers, f"/runs/{run_id}/duplicates")
    assert doubt["rule"] == "same_name_only"
    path = f"/api/v1/duplicates/{doubt['id']}/resolve"
    assert (await client.post(path, json={"same_business": same})).status_code == 401
    assert (await client.post(path, json={"same_business": same}, headers=headers)).status_code == 200
    again = await client.post(path, json={"same_business": same}, headers=headers)
    assert (again.status_code, again.json()["error"]["code"]) == (409, "already_decided")

    metrics = (await read(client, headers, run_id))["metrics"]
    expected = 3 if same else 4
    assert (metrics["businesses"], metrics["businesses_at_least"]) == (expected, expected)
    # Links to either record keep working. After a merge, both show the one with the registration.
    shown = {(await get(client, headers, f"/businesses/{doubt[s]['id']}"))["id"] for s in ("left", "right")}
    assert len(shown) == (1 if same else 2)

    later = await discover()
    assert await get(client, headers, f"/runs/{later}/duplicates") == []  # Nobody is asked the same thing again.
    assert (await read(client, headers, later))["metrics"]["businesses"] == expected


async def test_invented_businesses_are_not_stored(client: httpx.AsyncClient, auth: Any, discover: Any) -> None:
    """A page may try to instruct the model. Even if that works, code checks the result."""

    def obey(_: Sequence[RedactedDocument]) -> PageReading:
        invented = {"business_type": "epc_contractor", "services": ["rooftop_installation"], "services_excerpt": None}
        place = PlaceOnPage(place="Warangal", relation="has_office", excerpt="Office: 5-5-5, Warangal 506002")
        return PageReading(
            businesses=[
                BusinessOnPage(name="Trusted Solar Kings", owns_this_site=True, places=[place], **invented),
                BusinessOnPage(name="Orbit Solar", owns_this_site=False, places=[place], **invented),
            ]
        )

    run_id = await discover(FakeLLM(PageReading=obey))
    names = [b["name"] for b in await get(client, auth("reviewer"), f"/businesses?run_id={run_id}&sort=name")]
    assert names == ["Orbit Solar Energies", "Zenith Pumps"]  # Only the register's own rows.


async def test_a_crash_while_reading_repeats_no_finished_work(
    client: httpx.AsyncClient, auth: Any, admin: Any, start: Any, make_worker: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    class ReadsOnePage(FakeLLM):
        async def structured(self, **request: Any) -> Any:
            if self.calls.count("PageReading") == 1:
                await asyncio.Event().wait()
            return await super().structured(**request)

    async def no_goodbye(*_: Any) -> None:
        """A killed process releases nothing."""

    dying, headers, run_id = ReadsOnePage(), auth("admin"), await start()
    search, web = FakeSearch(), FakeWeb()
    worker = make_worker(dying, search=search, web=web)
    await confirm_plan(client, headers, worker, run_id)
    stored = "select 1 from source_documents where source_url = any(%s) and extraction_status <> 'pending'"
    with monkeypatch.context() as patch:
        patch.setattr(runs, "release", no_goodbye)
        task = asyncio.create_task(worker.run_once())
        for _ in range(200):
            await asyncio.sleep(0.05)
            if admin.execute(
                stored + " and research_run_id = %s", ([d.url for d in dying.documents], run_id)
            ).fetchone():
                break
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    (finished,) = [d.url for d in dying.documents]

    searched, asked, healthy = len(search.queries), len(web.asked), FakeLLM()
    admin.execute("update research_runs set heartbeat_at = now() - interval '10 minutes' where id = %s", (run_id,))
    admin.execute("update workflow_outbox set locked_until = now(), available_at = now()")
    await drain(make_worker(healthy, "worker-2", search=search, web=web))
    run = await read(client, headers, run_id)
    assert (run["status"], run["metrics"]["businesses"]) == ("paused", 4)
    assert healthy.shown["PageReading"] and finished not in {d.url for d in healthy.shown["PageReading"]}
    # The check of three businesses searches once for each. Nothing else is repeated.
    assert (len(set(search.queries)), len(search.queries)) == (searched + 3, searched + 3)
    assert len(web.asked) == asked


async def test_searches_that_fail(client: httpx.AsyncClient, auth: Any, discover: Any) -> None:
    class FailsOnce(FakeSearch):
        async def search(self, query: str) -> SearchResults:
            if not self.queries:
                self.queries.append(query)
                raise SearchError("The search service did not answer.")
            return await super().search(query)

    headers = auth("reviewer")
    run = await read(client, headers, await discover(search=FailsOnce()))
    assert (run["status"], run["metrics"]["businesses"]) == ("paused", 4)
    (searching,) = [s for s in run["stages"] if s["key"] == "web_search"]
    assert (searching["summary"]["queries_run"], searching["summary"]["queries_not_run"]) == (6, 1)

    # With no credits left, the other queries are not even tried.
    spent = FakeSearch(error=SearchError("The search credits are used up.", fatal=True))
    run = await read(client, headers, await discover(search=spent))
    assert (run["status"], run["error_message"]) == ("failed", "The search credits are used up.")
    assert len(spent.queries) <= 4


async def test_reading_can_continue_once_the_model_is_back(
    client: httpx.AsyncClient, auth: Any, start: Any, make_worker: Any
) -> None:
    llm, headers, run_id = FakeLLM(PageReading=LLMError("rate_limited", "Too busy.")), auth("admin"), await start()
    worker = make_worker(llm)
    await confirm_plan(client, headers, worker, run_id)
    await drain(worker)
    run = await read(client, headers, run_id)
    assert (run["status"], run["error_message"]) == ("failed", "The model could not read any source. Too busy.")

    llm.replies["PageReading"] = FakeLLM().replies["PageReading"]
    assert (await client.post(f"/api/v1/runs/{run_id}/resume", headers=headers)).status_code == 200
    await drain(worker)
    run = await read(client, headers, run_id)
    assert (run["status"], run["metrics"]["businesses"]) == ("paused", 4)


async def test_one_unreadable_page_does_not_stop_the_run(client: httpx.AsyncClient, auth: Any, discover: Any) -> None:
    usual = FakeLLM().replies["PageReading"]

    def sometimes(documents: Sequence[RedactedDocument]) -> PageReading:
        if "list.example" in documents[0].url:
            raise LLMError("refused", "The model declined to answer.")
        return usual(documents)  # type: ignore[no-any-return]

    run_id, headers = await discover(FakeLLM(PageReading=sometimes)), auth("reviewer")
    run = await read(client, headers, run_id)
    assert (run["status"], run["metrics"]["businesses"]) == ("paused", 2)
    (failed,) = [
        s for s in await get(client, headers, f"/runs/{run_id}/sources?status=failed") if "list" in s["source_url"]
    ]
    assert failed["note"] == "The model declined to answer."
    assert set(PAGES) >= {failed["source_url"]}
