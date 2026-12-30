"""One database per test worker, cloned from a migrated template."""

import hashlib
import time
from collections.abc import AsyncIterator, Callable, Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import jwt
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from psycopg.rows import dict_row

from app import security
from app.db import transaction
from app.graph.build import build_workflows
from app.graph.nodes import source_extractor
from app.main import app
from app.models import BusinessSegment
from app.services import campaigns, rate_limit
from app.worker import Worker, checkpointer
from scripts.migrate import MIGRATIONS, apply_migrations, setup_checkpoints
from tests.conftest import DATABASE_HOST, TEST_DATABASE
from tests.fakes import PAGES, FakeLLM, FakeSearch, FakeWeb, campaign_draft, dependencies, read_evidence, register_list
from tests.integration.workflow import GOAL, MORE, Search, confirm_plan, drain

ADMIN = f"postgresql://postgres:postgres@{DATABASE_HOST}"
# Stands in for the parts of Supabase Auth the migrations rely on.
BOOTSTRAP = """
create schema auth;
create table auth.users (
  id uuid primary key, email text, raw_app_meta_data jsonb default '{}', raw_user_meta_data jsonb default '{}');
grant usage on schema public to anon, authenticated;
"""


def _template_name() -> str:
    digest = hashlib.sha256(BOOTSTRAP.encode())
    for path in [*sorted(MIGRATIONS.glob("*.sql")), Path(apply_migrations.__code__.co_filename)]:
        digest.update(path.read_bytes())
    return f"claro_template_{digest.hexdigest()[:12]}"


@pytest.fixture(scope="session", autouse=True)
def database() -> Iterator[None]:
    template = _template_name()
    with psycopg.connect(f"{ADMIN}/postgres", autocommit=True) as conn:
        conn.execute("select pg_advisory_lock(7272741)")
        found = conn.execute("select 1 from pg_database where datname = %s", (template,)).fetchone()
        if not found:
            for (old,) in conn.execute(
                r"select datname from pg_database where datname like 'claro\_template\_%'"
            ).fetchall():
                conn.execute(f'drop database "{old}" with (force)')
            building = f"{template}_building"
            conn.execute(f'drop database if exists "{building}" with (force)')
            conn.execute(f'create database "{building}"')
            with psycopg.connect(f"{ADMIN}/{building}", autocommit=True) as target:
                target.execute(BOOTSTRAP)
                apply_migrations(target)
            setup_checkpoints(f"{ADMIN}/{building}")
            conn.execute(f'alter database "{building}" rename to "{template}"')
        conn.execute(f'drop database if exists "{TEST_DATABASE}" with (force)')
        conn.execute(f'create database "{TEST_DATABASE}" template "{template}"')
        # These databases are thrown away, so nothing has to wait for the disk.
        conn.execute(f'alter database "{TEST_DATABASE}" set synchronous_commit = off')
        conn.execute("select pg_advisory_unlock(7272741)")
    yield
    with psycopg.connect(f"{ADMIN}/postgres", autocommit=True) as conn:
        conn.execute(f'drop database if exists "{TEST_DATABASE}" with (force)')


@pytest.fixture
def admin(database: None) -> Iterator[psycopg.Connection[dict[str, Any]]]:
    """Table owner, used to arrange data and to prove the rules bind it too."""
    with psycopg.connect(f"{ADMIN}/{TEST_DATABASE}", autocommit=True, row_factory=dict_row) as conn:
        conn.execute("update budget_pools set committed_amount = 0, total_limit = 50000")
        yield conn


@pytest.fixture
def make_user(admin: psycopg.Connection[dict[str, Any]]) -> Callable[..., UUID]:
    def create(role: str = "admin", active: bool = True) -> UUID:
        user_id = uuid4()
        # Two statements, in the order Supabase Auth uses.
        admin.execute("insert into auth.users (id, email) values (%s, %s)", (user_id, f"{user_id.hex[:8]}@claro.test"))
        admin.execute(
            "update auth.users set raw_app_meta_data = jsonb_build_object('claro_role', %s::text) where id = %s",
            (role, user_id),
        )
        if not active:
            admin.execute("update users set is_active = false where id = %s", (user_id,))
        return user_id

    return create


@pytest.fixture
def make_run(admin: psycopg.Connection[dict[str, Any]], make_user: Callable[..., UUID]) -> Callable[..., UUID]:
    def create(status: str = "running") -> UUID:
        goal = admin.execute(
            "insert into acquisition_goals (created_by, original_goal, target_count, target_district, target_state)"
            " values (%s, 'Find solar installers near Warangal', 20, 'Warangal', 'Telangana') returning id",
            (make_user("operations_manager"),),
        ).fetchone()
        run = admin.execute(
            "insert into research_runs (goal_id, status) values (%s, %s) returning id", (goal["id"], status)
        ).fetchone()
        return run["id"]

    return create


@pytest.fixture
def make_campaign(admin: psycopg.Connection[dict[str, Any]], make_run: Callable[..., UUID]) -> Callable[..., UUID]:
    def create(*offers: tuple[str, int, int], status: str = "pending_approval", run_id: UUID | None = None) -> UUID:
        run = run_id or make_run()
        used = admin.execute("select count(*) n from business_segments where research_run_id = %s", (run,)).fetchone()
        key = ("established_epc", "small_contractors", "independent_engineering")[used["n"]]
        segment = admin.execute(
            "insert into business_segments (research_run_id, segment_key, segment_name, segment_description)"
            " values (%s, %s, 'Test segment', 'For tests') returning id",
            (run, key),
        ).fetchone()
        campaign = admin.execute(
            "insert into campaigns (research_run_id, segment_id, campaign_name, campaign_angle, value_proposition,"
            " target_audience, campaign_objective, rationale)"
            " values (%s, %s, 'Test campaign', 'a', 'v', 't', 'o', 'r') returning id",
            (run, segment["id"]),
        ).fetchone()["id"]
        for offer_type, reward, participants in offers:
            add_offer(admin, campaign, offer_type, reward, participants)
        if status != "draft":
            admin.execute("update campaigns set campaign_status = 'pending_approval' where id = %s", (campaign,))
        return campaign

    return create


@pytest.fixture
def make_ready(make_run: Callable[..., UUID], admin: psycopg.Connection[dict[str, Any]]) -> Callable[..., Any]:
    """Sound campaigns that wait for approval, without the research that leads to them."""
    groups = ("established_epc", "small_contractors", "independent_engineering")

    async def create(*drafts: Any, run_status: str = "completed") -> list[str]:
        run_id = make_run(run_status)
        async with transaction() as session:
            for draft, key in zip(drafts or (campaign_draft(),), groups, strict=False):
                segment = BusinessSegment(
                    id=uuid4(), research_run_id=run_id, segment_key=key, segment_name=key, segment_description="Test"
                )
                session.add(segment)
                await session.flush()
                planned = [o.offer_type for o in draft.offers]
                content = campaigns.from_draft(draft)
                await campaigns.create(session, run_id, segment.id, content, Decimal(50000), planned)
            await campaigns.finish_drafts(session, run_id)
        found = admin.execute(
            "select c.id from campaigns c join business_segments s on s.id = c.segment_id where c.research_run_id = %s"
            " and c.campaign_status = 'pending_approval' order by s.segment_key",
            (run_id,),
        ).fetchall()
        return [str(c["id"]) for c in found]

    return create


@pytest.fixture(autouse=True)
def fresh_rate_limits() -> None:
    rate_limit.reset()


def add_offer(conn: psycopg.Connection[Any], campaign: UUID, offer_type: str, reward: int, participants: int) -> None:
    conn.execute(
        "insert into campaign_offers (campaign_id, offer_type, offer_description, reward_per_engineer,"
        " target_participants, total_allocated_budget) values (%s, %s, 'Test offer', %s, %s, %s)",
        (campaign, offer_type, reward, participants, reward * participants),
    )


_KEY = ec.generate_private_key(ec.SECP256R1())
_OTHER_KEY = ec.generate_private_key(ec.SECP256R1())


class _TestKeys:
    def get_signing_key_from_jwt(self, _: str) -> Any:
        return _KEY.public_key()


@pytest.fixture(autouse=True)
def signing_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(security, "_jwks_client", lambda: _TestKeys())


def make_token(user_id: UUID, *, forged: bool = False, **claims: Any) -> str:
    payload = {
        "sub": str(user_id),
        "aud": "authenticated",
        "iss": "http://supabase.test/auth/v1",
        "exp": int(time.time()) + 300,
        **claims,
    }
    return jwt.encode(payload, _OTHER_KEY if forged else _KEY, algorithm="ES256")


@pytest.fixture
async def client(database: None) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://api.test") as http:
        yield http


@pytest.fixture
def auth(make_user: Callable[..., UUID]) -> Callable[..., dict[str, str]]:
    def headers(role: str = "admin") -> dict[str, str]:
        return {"Authorization": f"Bearer {make_token(make_user(role))}"}

    return headers


@pytest.fixture
async def make_worker(admin: Any, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Callable[..., Worker]]:
    # Each test starts with an empty queue and no businesses.
    admin.execute("update research_runs set status = 'cancelled' where status in ('pending', 'running', 'paused')")
    admin.execute("delete from workflow_outbox")
    admin.execute("truncate businesses cascade")
    monkeypatch.setattr(source_extractor, "parse_register", register_list)
    async with checkpointer() as saver:

        def create(
            llm: FakeLLM, name: str = "worker-1", search: FakeSearch | None = None, web: FakeWeb | None = None
        ) -> Worker:
            return Worker(build_workflows(dependencies(llm, search, web), saver), name)

        yield create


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


@pytest.fixture
def check(client: httpx.AsyncClient, auth: Any, start: Any, make_worker: Any) -> Callable[..., Any]:
    """Runs a whole research run on made-up pages."""

    async def run(
        script: Any = read_evidence,
        extra: dict[str, str] | None = None,
        readable: bool = True,
        replies: dict[str, Any] | None = None,
        goal: dict[str, Any] | None = None,
        **search: Any,
    ) -> str:
        extra = MORE if extra is None else extra
        llm = FakeLLM(EvidenceReading=script, **(replies or {}))
        web = FakeWeb({**PAGES, **extra} if readable else PAGES)
        worker = make_worker(llm, search=Search(extra, **search), web=web)
        run_id = await start(**(goal or {}))
        await confirm_plan(client, auth("admin"), worker, run_id)
        await drain(worker)
        return str(run_id)

    return run
