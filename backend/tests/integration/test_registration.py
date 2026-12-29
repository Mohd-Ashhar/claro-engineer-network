"""The public pages: registration for an approved campaign, and the leaderboard."""

from typing import Any
from uuid import uuid4

import httpx
import pytest

from app.services import registration
from app.services.registration_rules import registration_rules
from tests.fakes import FakeLLM, campaign_draft
from tests.integration.test_approval import error
from tests.integration.test_discovery import get
from tests.integration.workflow import decide, drain


@pytest.fixture
def open_page(client: httpx.AsyncClient, auth: Any, make_ready: Any, make_worker: Any) -> Any:
    """Approves a new campaign and returns its id and the API path of its registration page."""

    async def approve(**changes: Any) -> tuple[str, str]:
        reviewer, worker = auth("reviewer"), make_worker(FakeLLM())
        (campaign,) = await make_ready(campaign_draft(**changes))
        assert (await decide(client, reviewer, campaign)).status_code == 200
        await drain(worker)
        link = (await get(client, reviewer, f"/campaigns/{campaign}"))["registration_link"]["url"]
        return campaign, "/api/v1/join/" + link.rsplit("/", 1)[1]

    return approve


def form(**changes: Any) -> dict[str, Any]:
    return {
        "submission_id": str(uuid4()),
        "full_name": "Test Person One",
        "display_name": "SunnyOne",
        "business_name": "Test Solar Services",
        "member_type": "contractor",
        "district": "Warangal",
        "state": "Telangana",
        "years_experience": 4,
        "solar_experience": True,
        "services": ["installation", "maintenance"],
        "consent_given": True,
        "consent_version": registration_rules().consent_version,
        **changes,
    }


async def send(client: httpx.AsyncClient, page: str, **changes: Any) -> httpx.Response:
    return await client.post(f"{page}/register", json=form(**changes))


# --- The page -----------------------------------------------------------------


async def test_the_page_shows_what_was_approved_and_nothing_else(client: httpx.AsyncClient, open_page: Any) -> None:
    _, page = await open_page()
    reply = await client.get(page)
    data = reply.json()["data"]
    assert set(data["invitation"]) == {"en", "te"}
    assert [(o["offer_type"], o["limited_to"], o["still_open"]) for o in data["offers"]] == [
        ("referral_bonus", 10, True)
    ]
    assert data["offers"][0]["conditions"][0]["te"] != data["offers"][0]["conditions"][0]["en"]
    assert (data["districts"], data["consent_version"]) == (["Warangal", "Hanamkonda"], "v2")
    # Nothing about costs, the research or who was invited.
    for inside in ("budget", "3000", "rationale", "run_id", "campaign_id", "score"):
        assert inside not in reply.text
    assert reply.headers["cache-control"] == "no-store"


async def test_only_an_approved_campaign_has_a_page(
    client: httpx.AsyncClient, open_page: Any, admin: Any, make_ready: Any
) -> None:
    campaign, page = await open_page()
    admin.execute("update campaigns set campaign_status = 'paused' where id = %s", (campaign,))
    unknown = "/api/v1/join/" + "a" * 43
    (waiting,) = await make_ready()
    for path in (page, unknown, f"/api/v1/join/{waiting}"):
        assert error(await client.get(path)) == (404, "invitation_not_found")
        assert error(await send(client, path)) == (404, "invitation_not_found")
    assert (
        admin.execute("select count(*) n from registrations where campaign_id = %s", (campaign,)).fetchone()["n"] == 0
    )


async def test_the_link_is_not_in_the_database(client: httpx.AsyncClient, open_page: Any, admin: Any) -> None:
    campaign, page = await open_page()
    stored = admin.execute("select token_hash h from campaign_invitations where campaign_id = %s", (campaign,))
    kept = stored.fetchone()["h"]
    assert kept not in page and page.rsplit("/", 1)[1] not in kept
    assert (await client.get(f"/api/v1/join/{kept}")).status_code == 404


# --- Registering --------------------------------------------------------------


async def test_a_registration_reaches_the_leaderboard(
    client: httpx.AsyncClient, auth: Any, open_page: Any, admin: Any
) -> None:
    admin.execute("truncate registrations cascade")
    campaign, page = await open_page()
    done = await send(client, page)
    assert done.status_code == 201, done.text
    assert done.json()["data"] == {
        "display_name": "SunnyOne",
        "points": [
            {"reason": "joined", "points": 50},
            {"reason": "solar_experience", "points": 30},
            {"reason": "multiple_services", "points": 20},
        ],
    }
    board = await client.get("/api/v1/leaderboard")
    assert board.json()["data"] == [
        {
            "rank": 1,
            "display_name": "SunnyOne",
            "district": "Warangal",
            "state": "Telangana",
            "points": 100,
            "benefits": ["Referral bonus"],
        }
    ]
    operator = auth("operations_manager")
    (row,) = await get(client, operator, f"/campaigns/{campaign}/registrations")
    assert (row["full_name"], row["points"], row["consent_version"]) == ("Test Person One", 100, "v2")
    assert (await get(client, operator, f"/campaigns/{campaign}"))["registration_link"]["registrations"] == 1
    # The outcome comes from the registration itself.
    events = admin.execute(
        "select event_type t, tester_identifier i from campaign_events where campaign_id = %s", (campaign,)
    )
    assert events.fetchall() == [{"t": "joined", "i": None}]


async def test_personal_details_are_not_for_everyone(client: httpx.AsyncClient, auth: Any, open_page: Any) -> None:
    campaign, page = await open_page()
    await send(client, page, full_name="Hidden Name", business_name="Hidden Firm")
    path = f"/api/v1/campaigns/{campaign}/registrations"
    assert error(await client.get(path, headers=auth("reviewer"))) == (403, "forbidden")
    assert (await client.get(path)).status_code == 401
    for text in ((await client.get("/api/v1/leaderboard")).text, (await client.get(page)).text):
        assert "Hidden" not in text


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"consent_given": False}, "invalid_request"),
        ({"consent_given": None}, "invalid_request"),
        ({"consent_version": "v0"}, "consent_outdated"),
        # Points come from the server only, and no field exists for what must not be collected.
        ({"points": 100}, "invalid_request"),
        ({"phone": "9000000001"}, "invalid_request"),
        ({"aadhaar": "234567890123"}, "invalid_request"),
        ({"full_name": "Ravi 9000000001"}, "contact_info_rejected"),
        ({"display_name": "ABCDE1234F"}, "contact_info_rejected"),
        ({"business_name": "mail me@example.com"}, "contact_info_rejected"),
        ({"full_name": " "}, "invalid_request"),
        ({"district": "Hyderabad"}, "outside_area"),
        ({"state": "Karnataka"}, "outside_area"),
        ({"years_experience": 61}, "invalid_request"),
        ({"services": ["roofing"]}, "invalid_request"),
        ({"member_type": "friend"}, "invalid_request"),
    ],
)
async def test_what_a_registration_may_not_contain(
    client: httpx.AsyncClient, open_page: Any, admin: Any, changes: dict[str, Any], code: str
) -> None:
    campaign, page = await open_page()
    refused = await send(client, page, **changes)
    assert refused.json()["error"]["code"] == code
    # What was typed is not repeated in the answer, since answers can be logged.
    assert "9000000001" not in refused.text
    count = admin.execute("select count(*) n from registrations where campaign_id = %s", (campaign,)).fetchone()
    assert count["n"] == 0


async def test_a_name_with_a_title_is_fine(client: httpx.AsyncClient, open_page: Any) -> None:
    _, page = await open_page()
    assert (await send(client, page, full_name="Mr. K. Test Person")).status_code == 201


async def test_a_double_tap_registers_once(client: httpx.AsyncClient, open_page: Any, admin: Any) -> None:
    (campaign, page), (_, other_page) = await open_page(), await open_page()
    same = {"submission_id": str(uuid4()), "solar_experience": False, "services": []}
    first, second = await send(client, page, **same), await send(client, page, **same)
    assert (first.status_code, second.status_code) == (201, 201)
    assert first.json()["data"] == second.json()["data"]
    assert first.json()["data"]["points"] == [{"reason": "joined", "points": 50}]
    count = admin.execute("select count(*) n from registrations where campaign_id = %s", (campaign,)).fetchone()
    assert count["n"] == 1
    # The answer for one campaign is not given away through the link of another.
    assert error(await send(client, other_page, **same)) == (409, "submission_used")


async def test_an_offer_says_when_its_places_are_taken(
    client: httpx.AsyncClient, open_page: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, page = await open_page()

    async def ten(*_: Any) -> int:
        return 10

    monkeypatch.setattr(registration, "_count", ten)
    assert (await client.get(page)).json()["data"]["offers"][0]["still_open"] is False


# --- The leaderboard ----------------------------------------------------------


async def test_ranks_and_filters(client: httpx.AsyncClient, open_page: Any, admin: Any) -> None:
    admin.execute("truncate registrations cascade")
    _, page = await open_page()
    await send(client, page, display_name="Half", services=[])
    await send(client, page, display_name="Full")
    await send(client, page, display_name="Full too", district="hanumakonda")
    await send(client, page, display_name="Starter", solar_experience=False, services=[])

    async def board(query: str = "") -> list[tuple[int, str, int]]:
        rows = (await client.get(f"/api/v1/leaderboard{query}")).json()["data"]
        return [(r["rank"], r["display_name"], r["points"]) for r in rows]

    assert await board() == [(1, "Full", 100), (1, "Full too", 100), (3, "Half", 80), (4, "Starter", 50)]
    assert await board("?district=Hanamkonda") == [(1, "Full too", 100)]
    assert await board("?state=telangana&limit=1") == [(1, "Full", 100)]
    assert await board("?state=Kerala") == []
    assert error(await client.get("/api/v1/leaderboard?district=Hyderabad")) == (422, "outside_area")


async def test_the_public_pages_are_limited(client: httpx.AsyncClient, open_page: Any) -> None:
    _, page = await open_page()
    replies = [(await send(client, page, full_name="")).status_code for _ in range(11)]
    assert replies == [422] * 10 + [429]
    assert (await client.get(page)).status_code == 200


# --- Closing the page and deleting a registration ------------------------------


async def test_a_page_can_be_closed_for_a_while(client: httpx.AsyncClient, auth: Any, open_page: Any) -> None:
    (campaign, page), operator = await open_page(), auth("operations_manager")
    path = f"/api/v1/campaigns/{campaign}"
    assert error(await client.post(f"{path}/pause", headers=auth("reviewer"))) == (403, "forbidden")
    assert error(await client.post(f"{path}/reopen", headers=operator)) == (409, "invalid_transition")
    closed = (await client.post(f"{path}/pause", headers=operator)).json()["data"]
    assert (closed["status"], float(closed["committed_budget"])) == ("paused", 3000)
    assert error(await send(client, page)) == (404, "invitation_not_found")
    assert (await client.post(f"{path}/reopen", headers=operator)).json()["data"]["status"] == "approved"
    assert (await send(client, page)).status_code == 201


async def test_a_person_can_be_deleted_on_request(
    client: httpx.AsyncClient, auth: Any, open_page: Any, admin: Any
) -> None:
    admin.execute("truncate registrations cascade")
    (campaign, page), operator = await open_page(), auth("operations_manager")
    for name in ("SunnyOne", "SunnyTwo"):
        assert (await send(client, page, display_name=name)).status_code == 201
    listed = await get(client, operator, f"/campaigns/{campaign}/registrations")
    leaving = next(r["id"] for r in listed if r["display_name"] == "SunnyOne")
    path = f"/api/v1/campaigns/{campaign}/registrations/{leaving}"
    assert error(await client.delete(path, headers=auth("reviewer"))) == (403, "forbidden")
    wrong = f"/api/v1/campaigns/{uuid4()}/registrations/{leaving}"
    assert error(await client.delete(wrong, headers=operator)) == (404, "not_found")
    assert (await client.delete(path, headers=operator)).status_code == 204
    assert error(await client.delete(path, headers=operator)) == (404, "not_found")
    left = (await client.get("/api/v1/leaderboard")).json()["data"]
    assert [row["display_name"] for row in left] == ["SunnyTwo"]
    for table in ("leaderboard_points", "campaign_events"):
        query = f"select count(distinct registration_id) n from {table} where registration_id is not null"
        assert admin.execute(query).fetchone()["n"] == 1
