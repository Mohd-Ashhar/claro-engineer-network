from collections.abc import Callable
from typing import Any
from uuid import uuid4

import httpx
import pytest

from app import main
from tests.integration.conftest import make_token

ME = "/api/v1/me"


async def test_valid_token_returns_the_stored_role(client: httpx.AsyncClient, make_user: Callable[..., Any]) -> None:
    # The token claims to be an admin. The users table says otherwise, and wins.
    token = make_token(make_user("reviewer"), role="admin", app_metadata={"claro_role": "admin"})
    response = await client.get(ME, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.json()["data"]["role"] == "reviewer"


@pytest.mark.parametrize(
    "claims",
    [{"exp": 1}, {"aud": "anon"}, {"iss": "https://elsewhere.test/auth/v1"}, {"forged": True}],
    ids=["expired", "audience", "issuer", "signature"],
)
async def test_bad_tokens_are_rejected(client: httpx.AsyncClient, make_user: Any, claims: dict[str, Any]) -> None:
    token = make_token(make_user(), **claims)
    response = await client.get(ME, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_token"


async def test_missing_unknown_and_inactive_users(client: httpx.AsyncClient, make_user: Any) -> None:
    assert (await client.get(ME)).json()["error"]["code"] == "not_authenticated"
    for user_id in (uuid4(), make_user("admin", active=False)):
        response = await client.get(ME, headers={"Authorization": f"Bearer {make_token(user_id)}"})
        assert (response.status_code, response.json()["error"]["code"]) == (403, "account_inactive")


async def test_dashboard_uses_stored_rows(client: httpx.AsyncClient, auth: Any, make_campaign: Any) -> None:
    make_campaign(("joining_kit", 500, 20))
    data = (await client.get("/api/v1/dashboard/summary", headers=auth("operations_manager"))).json()["data"]
    assert data["campaigns_awaiting_approval"] >= 1
    assert data["research_runs"] >= 1
    assert data["budget"]["total_limit"] == "50000.00"
    assert data["recent_campaigns"][0]["campaign_name"] == "Test campaign"


async def test_health_and_readiness(client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    async def fine() -> None: ...

    async def down() -> None:
        raise ConnectionError("no database")

    assert (await client.get("/health")).json() == {"status": "ok"}
    monkeypatch.setattr(main, "_check_auth", fine)
    ready = await client.get("/ready")
    assert (ready.status_code, ready.json()["checks"]) == (200, {"database": "ok", "auth": "ok"})
    monkeypatch.setattr(main, "_check_database", down)
    not_ready = await client.get("/ready")
    assert (not_ready.status_code, not_ready.json()["checks"]["database"]) == (503, "failed")


async def test_errors_share_one_shape(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/nothing-here")
    body = response.json()
    assert body["success"] is False
    assert body["error"]["request_id"] == response.headers["X-Request-ID"]


def test_user_access_follows_the_role_set_in_supabase_auth(admin: Any, make_user: Any) -> None:
    def stored(user_id: Any) -> tuple[str, bool]:
        row = admin.execute("select role, is_active from users where id = %s", (user_id,)).fetchone()
        return row["role"], row["is_active"]

    def set_metadata(user_id: Any, metadata: str) -> None:
        admin.execute("update auth.users set raw_app_meta_data = %s::jsonb where id = %s", (metadata, user_id))

    user = make_user("reviewer")
    assert stored(user) == ("reviewer", True)
    set_metadata(user, '{"claro_role": "admin"}')
    assert stored(user) == ("admin", True)

    # An unrelated change must not give access back to a deactivated user.
    admin.execute("update users set is_active = false where id = %s", (user,))
    set_metadata(user, '{"claro_role": "admin", "provider": "email"}')
    assert stored(user) == ("admin", False)

    # No role means no access, whether it was removed or never set.
    other = make_user("admin")
    set_metadata(other, "{}")
    assert stored(other)[1] is False
    stray = uuid4()
    admin.execute("insert into auth.users (id, email) values (%s, 'stray@claro.test')", (stray,))
    assert stored(stray)[1] is False
