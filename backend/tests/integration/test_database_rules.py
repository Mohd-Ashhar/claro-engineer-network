"""Rules enforced by Postgres, checked without going through the application."""

import threading
from collections.abc import Callable
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest

from scripts.migrate import refuse_other_project
from tests.conftest import BACKEND_PASSWORD, DATABASE_HOST, TEST_DATABASE
from tests.integration.conftest import ADMIN, add_offer

Conn = psycopg.Connection[dict[str, Any]]
BACKEND = f"postgresql://app_backend:{BACKEND_PASSWORD}@{DATABASE_HOST}/{TEST_DATABASE}"


def committed(admin: Conn) -> int:
    return int(admin.execute("select committed_amount n from budget_pools").fetchone()["n"])


def run_together(*jobs: Callable[[psycopg.Connection[Any]], Any]) -> list[str]:
    """Run each job in its own transaction, all released at the same moment."""
    barrier = threading.Barrier(len(jobs))
    results = [""] * len(jobs)

    def work(index: int, job: Callable[[psycopg.Connection[Any]], Any]) -> None:
        with psycopg.connect(f"{ADMIN}/{TEST_DATABASE}") as conn:
            barrier.wait()
            try:
                job(conn)
                conn.commit()
                results[index] = "ok"
            except psycopg.Error as exc:
                results[index] = str(exc.diag.message_primary)

    threads = [threading.Thread(target=work, args=(i, job)) for i, job in enumerate(jobs)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)
    return results


# --- Reward limit -----------------------------------------------------------


def test_single_reward_above_limit_is_rejected(admin: Conn, make_campaign: Callable[..., UUID]) -> None:
    campaign = make_campaign(status="draft")
    with pytest.raises(psycopg.errors.CheckViolation):
        add_offer(admin, campaign, "joining_kit", 1001, 1)


def test_combined_reward_limit_covers_all_offers(admin: Conn, make_campaign: Callable[..., UUID]) -> None:
    campaign = make_campaign(("joining_kit", 600, 5), status="draft")
    with pytest.raises(psycopg.errors.CheckViolation, match="reward_limit_exceeded"):
        add_offer(admin, campaign, "referral_bonus", 600, 5)
    add_offer(admin, campaign, "referral_bonus", 400, 5)  # exactly 1,000 is allowed
    with pytest.raises(psycopg.errors.CheckViolation, match="reward_limit_exceeded"):
        admin.execute(
            "update campaign_offers set reward_per_engineer = 401, total_allocated_budget = 2005"
            " where campaign_id = %s and offer_type = 'referral_bonus'",
            (campaign,),
        )


def test_simultaneous_offers_cannot_pass_the_combined_limit(admin: Conn, make_campaign: Callable[..., UUID]) -> None:
    campaign = make_campaign(status="draft")
    results = run_together(
        lambda c: add_offer(c, campaign, "joining_kit", 600, 5),
        lambda c: add_offer(c, campaign, "referral_bonus", 600, 5),
    )
    assert sorted(results) == ["ok", "reward_limit_exceeded"]


def test_total_must_match_reward_times_participants(admin: Conn, make_campaign: Callable[..., UUID]) -> None:
    campaign = make_campaign(status="draft")
    with pytest.raises(psycopg.errors.CheckViolation):
        admin.execute(
            "insert into campaign_offers (campaign_id, offer_type, offer_description, reward_per_engineer,"
            " target_participants, total_allocated_budget) values (%s, 'joining_kit', 'x', 500, 20, 1)",
            (campaign,),
        )


# --- Shared budget ----------------------------------------------------------


def test_approval_commits_the_budget(admin: Conn, make_user: Any, make_campaign: Any) -> None:
    campaign = make_campaign(("joining_kit", 500, 20))
    remaining = admin.execute(
        "select commit_campaign_budget(%s, %s, 1) r", (campaign, make_user("reviewer"))
    ).fetchone()["r"]
    assert (int(remaining), committed(admin)) == (40000, 10000)


def test_budget_boundary(admin: Conn, make_user: Any, make_campaign: Any) -> None:
    reviewer = make_user("reviewer")
    exact = make_campaign(("joining_kit", 1000, 50))
    admin.execute("select commit_campaign_budget(%s, %s, 1)", (exact, reviewer))
    assert committed(admin) == 50000
    with pytest.raises(psycopg.errors.CheckViolation, match="budget_exceeded"):
        admin.execute("select commit_campaign_budget(%s, %s, 1)", (make_campaign(("joining_kit", 1, 1)), reviewer))
    assert committed(admin) == 50000


def test_simultaneous_approvals_cannot_overspend(admin: Conn, make_user: Any, make_campaign: Any) -> None:
    reviewer = make_user("reviewer")
    first, second = make_campaign(("joining_kit", 1000, 30)), make_campaign(("joining_kit", 1000, 30))
    results = run_together(
        lambda c: c.execute("select commit_campaign_budget(%s, %s, 1)", (first, reviewer)),
        lambda c: c.execute("select commit_campaign_budget(%s, %s, 1)", (second, reviewer)),
    )
    assert sorted(results) == ["budget_exceeded", "ok"]
    assert committed(admin) == 30000


def test_same_campaign_approved_twice_commits_once(admin: Conn, make_user: Any, make_campaign: Any) -> None:
    reviewer, campaign = make_user("reviewer"), make_campaign(("joining_kit", 100, 10))
    approve = lambda c: c.execute("select commit_campaign_budget(%s, %s, 1)", (campaign, reviewer))  # noqa: E731
    assert sorted(run_together(approve, approve)) == ["invalid_transition", "ok"]
    assert committed(admin) == 1000


def test_limits_bind_direct_sql(admin: Conn, make_campaign: Any) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        admin.execute("update budget_pools set committed_amount = 50001")
    with pytest.raises(psycopg.errors.CheckViolation):
        admin.execute("update budget_pools set total_limit = 60000")
    campaign = make_campaign(("joining_kit", 100, 10))
    with pytest.raises(psycopg.errors.CheckViolation, match="approval_requires_commitment"):
        admin.execute("update campaigns set campaign_status = 'approved' where id = %s", (campaign,))


@pytest.mark.parametrize(
    ("role", "version", "error"),
    [("operations_manager", 1, "reviewer_not_permitted"), ("reviewer", 2, "stale_version")],
)
def test_commit_checks_reviewer_and_version(
    admin: Conn, make_user: Any, make_campaign: Any, role: str, version: int, error: str
) -> None:
    campaign = make_campaign(("joining_kit", 100, 10))
    with pytest.raises(psycopg.Error, match=error):
        admin.execute("select commit_campaign_budget(%s, %s, %s)", (campaign, make_user(role), version))
    assert committed(admin) == 0


def test_offers_are_locked_after_approval(admin: Conn, make_user: Any, make_campaign: Any) -> None:
    campaign = make_campaign(("joining_kit", 100, 10))
    admin.execute("select commit_campaign_budget(%s, %s, 1)", (campaign, make_user()))
    for statement in (
        "update campaign_offers set offer_description = 'changed' where campaign_id = %s",
        "delete from campaign_offers where campaign_id = %s",
    ):
        with pytest.raises(psycopg.errors.CheckViolation, match="offer_locked"):
            admin.execute(statement, (campaign,))


# --- Status, approvals and registration --------------------------------------


@pytest.mark.parametrize("target", ["approved", "rejected", "paused", "completed", "needs_revision"])
def test_draft_can_only_be_submitted(admin: Conn, make_campaign: Any, target: str) -> None:
    campaign = make_campaign(("joining_kit", 100, 10), status="draft")
    with pytest.raises(psycopg.errors.CheckViolation, match="invalid_transition"):
        admin.execute("update campaigns set campaign_status = %s where id = %s", (target, campaign))


def test_approval_history_is_append_only(admin: Conn, make_user: Any, make_campaign: Any) -> None:
    admin.execute(
        "insert into approvals (campaign_id, reviewer_id, action, comments, campaign_version, previous_status,"
        " new_status) values (%s, %s, 'rejected', 'Too expensive', 1, 'pending_approval', 'rejected')",
        (make_campaign(("joining_kit", 1, 1)), make_user()),
    )
    for statement in ("update approvals set comments = 'x'", "delete from approvals", "truncate approvals"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege, match="append_only"):
            admin.execute(statement)


def test_whoever_turns_a_campaign_down_says_why(admin: Conn, make_user: Any, make_campaign: Any) -> None:
    decide = (
        "insert into approvals (campaign_id, reviewer_id, action, comments, campaign_version, previous_status,"
        " new_status) values (%s, %s, %s, %s, 1, 'pending_approval', 'x')"
    )
    campaign, reviewer = make_campaign(("joining_kit", 1, 1)), make_user()
    for action, comment in (("rejected", None), ("requested_revision", "  ")):
        with pytest.raises(psycopg.errors.CheckViolation, match="approvals_reason_given"):
            admin.execute(decide, (campaign, reviewer, action, comment))
    with pytest.raises(psycopg.errors.CheckViolation, match="contact_info_rejected"):
        admin.execute(decide, (campaign, reviewer, "rejected", "Call 9000000001"))
    admin.execute(decide, (campaign, reviewer, "approved", None))
    with pytest.raises(psycopg.errors.UniqueViolation):
        admin.execute(decide, (campaign, reviewer, "approved", None))


def add_message(conn: psycopg.Connection[Any], campaign: UUID, body: str = "Join the network") -> None:
    conn.execute(
        "insert into campaign_messages (campaign_id, language, message_type, message_body)"
        " values (%s, 'en', 'initial_outreach', %s)",
        (campaign, body),
    )


def test_texts_are_locked_after_approval(admin: Conn, make_user: Any, make_campaign: Any) -> None:
    campaign = make_campaign(("joining_kit", 100, 10))
    add_message(admin, campaign)
    admin.execute("update campaigns set campaign_name = 'Changed in time', version = 2 where id = %s", (campaign,))
    admin.execute("select commit_campaign_budget(%s, %s, 2)", (campaign, make_user()))
    for statement in (
        "update campaign_messages set message_body = 'changed' where campaign_id = %s",
        "delete from campaign_messages where campaign_id = %s",
        "insert into campaign_messages (campaign_id, language, message_type, message_body)"
        " values (%s, 'te', 'invitation', 'x')",
        "update campaigns set value_proposition = 'changed' where id = %s",
        "update campaigns set version = 3 where id = %s",
    ):
        with pytest.raises(psycopg.errors.CheckViolation, match="campaign_locked"):
            admin.execute(statement, (campaign,))
    admin.execute("update campaigns set campaign_status = 'paused' where id = %s", (campaign,))


def test_open_problems_block_every_step_forward(admin: Conn, make_user: Any, make_campaign: Any) -> None:
    problem = """update campaigns set problems = '[{"code": "promise", "message": "x"}]' where id = %s"""
    draft, waiting = make_campaign(("joining_kit", 1, 1), status="draft"), make_campaign(("joining_kit", 1, 1))
    for campaign in (draft, waiting):
        admin.execute(problem, (campaign,))
    with pytest.raises(psycopg.errors.CheckViolation, match="campaign_has_problems"):
        admin.execute("update campaigns set campaign_status = 'pending_approval' where id = %s", (draft,))
    with pytest.raises(psycopg.errors.CheckViolation, match="campaign_has_problems"):
        admin.execute("select commit_campaign_budget(%s, %s, 1)", (waiting, make_user()))
    assert committed(admin) == 0
    admin.execute("update campaigns set campaign_status = 'rejected' where id = %s", (waiting,))


def test_campaigns_carry_no_contact_details(admin: Conn, make_campaign: Any) -> None:
    campaign = make_campaign(("joining_kit", 1, 1))
    with pytest.raises(psycopg.errors.CheckViolation, match="contact_info_rejected"):
        add_message(admin, campaign, "Call 9000000001")
    for statement in (
        "update campaigns set campaign_angle = 'mail info@example.com' where id = %s",
        "update campaign_offers set offer_description = 'Call 9000000001' where campaign_id = %s",
    ):
        with pytest.raises(psycopg.errors.CheckViolation, match="contact_info_rejected"):
            admin.execute(statement, (campaign,))


def test_unapproved_campaign_takes_no_registrations(admin: Conn, make_campaign: Any) -> None:
    campaign = make_campaign(("joining_kit", 100, 10))
    with pytest.raises(psycopg.errors.CheckViolation, match="campaign_not_approved"):
        admin.execute("insert into campaign_invitations (campaign_id, token_hash) values (%s, 'x')", (campaign,))
    with pytest.raises(psycopg.errors.CheckViolation, match="campaign_not_approved"):
        admin.execute(
            "insert into registrations (campaign_id, submission_id, full_name, display_name, member_type, district,"
            " state, years_experience, solar_experience, consent_given, consent_version) values"
            " (%s, %s, 'Test Person', 'Tester', 'engineer', 'Warangal', 'Telangana', 2, true, true, 'v1')",
            (campaign, uuid4()),
        )


def register(conn: psycopg.Connection[Any], campaign: UUID) -> None:
    conn.execute(
        "insert into registrations (campaign_id, submission_id, full_name, display_name, member_type, district,"
        " state, years_experience, solar_experience, consent_given, consent_version) values"
        " (%s, %s, 'Test Person', 'Tester', 'engineer', 'Warangal', 'Telangana', 2, true, true, 'v2')",
        (campaign, uuid4()),
    )


def test_nobody_registers_while_the_page_is_being_closed(admin: Conn, make_user: Any, make_campaign: Any) -> None:
    campaign = make_campaign(("joining_kit", 100, 10))
    admin.execute("select commit_campaign_budget(%s, %s, 1)", (campaign, make_user("reviewer")))
    register(admin, campaign)
    results: list[str] = []

    def late() -> None:
        results.extend(run_together(lambda c: register(c, campaign)))

    with psycopg.connect(f"{ADMIN}/{TEST_DATABASE}") as closing:
        closing.execute("update campaigns set campaign_status = 'paused' where id = %s", (campaign,))
        thread = threading.Thread(target=late)
        thread.start()
        # The registration waits for the decision instead of going by the old status.
        thread.join(timeout=0.5)
        assert thread.is_alive() and not results
        closing.commit()
    thread.join(timeout=20)
    assert results == ["campaign_not_approved"]


# --- Contact details ---------------------------------------------------------


@pytest.mark.parametrize(
    "text", ["Call 9876543210", "+91 98765 43210", "09876543210", "98765-43210", "mail info@example.co.in now"]
)
def test_contact_details_cannot_be_stored(admin: Conn, make_run: Any, text: str) -> None:
    run = make_run()
    with pytest.raises(psycopg.errors.CheckViolation, match="contact_info_rejected") as caught:
        admin.execute(
            "insert into source_documents (research_run_id, source_url, canonical_url, source_type, source_name,"
            " publisher_family, access_mode, content_text)"
            " values (%s, 'https://a.test/', 'https://a.test/', 'other', 'A', 'a.test', 'fetched', %s)",
            (run, text),
        )
    assert text not in str(caught.value.diag.message_detail)
    with pytest.raises(psycopg.errors.CheckViolation, match="contact_info_rejected"):
        admin.execute(
            "insert into agent_execution_logs (research_run_id, agent_name, node_name, execution_status, error_message)"
            " values (%s, 'scout', 'n', 'failed', %s)",
            (run, text),
        )


@pytest.mark.parametrize(
    "text",
    [
        "TSRE180001",
        "Warangal 506 001",
        "2026-12-29T10:11:12.987654+00:00",
        "U40106TG2015PTC099999",
        "67812345-9876-4321-9876-7f0123456789",
    ],
)
def test_identifiers_are_not_mistaken_for_contact_details(admin: Conn, text: str) -> None:
    assert admin.execute("select contains_contact_info(%s) r", (text,)).fetchone()["r"] is False


# --- Roles and row level security ---------------------------------------------


def test_every_table_has_row_level_security(admin: Conn) -> None:
    rows = admin.execute(
        "select relname, relrowsecurity from pg_class join pg_namespace n on n.oid = relnamespace"
        " where nspname = 'public' and relkind = 'r'"
    ).fetchall()
    assert len(rows) >= 27
    assert [r["relname"] for r in rows if not r["relrowsecurity"]] == []


@pytest.mark.parametrize("role", ["anon", "authenticated"])
def test_browser_roles_can_read_nothing(admin: Conn, role: str) -> None:
    tables = [r["tablename"] for r in admin.execute("select tablename from pg_tables where schemaname = 'public'")]
    admin.execute(f"set role {role}")
    try:
        for table in tables:
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                admin.execute(f'select 1 from public."{table}"')
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            admin.execute("select public.commit_campaign_budget(gen_random_uuid(), gen_random_uuid(), 1)")
    finally:
        admin.execute("reset role")


def test_application_role_cannot_bypass_the_rules(make_campaign: Any) -> None:
    campaign = make_campaign(("joining_kit", 100, 10))
    with psycopg.connect(BACKEND, autocommit=True) as conn:
        assert conn.execute("select count(*) from campaigns").fetchone()[0] >= 1
        for statement in (
            "update budget_pools set committed_amount = 0",
            f"update campaigns set committed_budget = 0 where id = '{campaign}'",
            f"update campaigns set approved_at = now() where id = '{campaign}'",
            "update users set role = 'admin'",
            "update leaderboard_points set points = 100",
            "update registrations set consent_version = 'v2'",
            "delete from approvals",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(statement)


def test_user_without_an_assigned_role_is_inactive(admin: Conn) -> None:
    user_id = uuid4()
    admin.execute("insert into auth.users (id, email) values (%s, 'stray@claro.test')", (user_id,))
    row = admin.execute("select role, is_active from users where id = %s", (user_id,)).fetchone()
    assert row == {"role": "operations_manager", "is_active": False}


def test_a_database_of_another_project_is_refused() -> None:
    with psycopg.connect(f"{ADMIN}/{TEST_DATABASE}") as conn:
        refuse_other_project(conn)
        conn.execute("alter schema claro_meta rename to something_else")
        with pytest.raises(SystemExit, match="did not create"):
            refuse_other_project(conn)
        conn.rollback()
