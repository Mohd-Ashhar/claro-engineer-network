import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from scripts.prod_env import ASKED, PLAIN, SECRET, Mistake, complete, derive, parameter, store, text

REF = "abcdefghijklmnopqrst"
POOLER = f"postgresql://postgres.{REF}:secret@aws-1-ap-south-1.pooler.supabase.com:5432/postgres"
FILLED_IN = {
    "CLARO_PUBLIC_BASE_URL": "https://partners.example.com",
    "CLARO_DATABASE_ADMIN_URL": POOLER,
    "CLARO_SUPABASE_PUBLISHABLE_KEY": "sb_publishable_x",
    "CLARO_SUPABASE_SECRET_KEY": "sb_secret_x",
    "ANTHROPIC_API_KEY": "a",
    "TAVILY_API_KEY": "t",
}


def test_addresses_come_from_the_pooler_string() -> None:
    values = derive(POOLER, "pw")
    assert values["CLARO_SUPABASE_URL"] == f"https://{REF}.supabase.co"
    assert values["CLARO_DATABASE_URL"] == (
        f"postgresql://app_backend.{REF}:pw@aws-1-ap-south-1.pooler.supabase.com:5432/postgres?sslmode=require"
    )


@pytest.mark.parametrize(
    ("url", "part"),
    [
        (POOLER.replace("secret", "[YOUR-PASSWORD]"), "without the brackets"),
        (POOLER.replace(":5432", ":6543"), "transaction pooler"),
        (f"postgresql://postgres:secret@db.{REF}.supabase.co:5432/postgres", "session pooler"),
        ("postgresql://postgres:postgres@127.0.0.1:55322/postgres", "session pooler"),
        (POOLER.replace("secret", "a/b"), "not a valid address"),
    ],
)
def test_wrong_connection_strings_are_explained(url: str, part: str) -> None:
    with pytest.raises(Mistake, match=part):
        derive(url, "pw")


def test_an_empty_file_lists_everything_a_person_must_supply() -> None:
    values, to_do = complete({}, {"ANTHROPIC_API_KEY": "a", "CLARO_APP_SECRET": "local", "CLARO_ENV": "local"})
    assert [line.split(":")[0] for line in to_do] == [key for key in ASKED if key != "ANTHROPIC_API_KEY"]
    assert values["ANTHROPIC_API_KEY"] == "a"
    # The local secret must not be reused.
    assert values["CLARO_APP_SECRET"] not in ("", "local")
    assert values["CLARO_ENV"] == "production"


def test_running_it_again_keeps_the_secrets() -> None:
    first, _ = complete(FILLED_IN, {})
    second, to_do = complete(first, {})
    assert to_do == []
    assert second == first
    assert f"CLARO_APP_SECRET={first['CLARO_APP_SECRET']}\n" in text(second)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("CLARO_PUBLIC_BASE_URL", "http://partners.example.com"),
        ("CLARO_PUBLIC_BASE_URL", "https://partners.example.com/"),
        ("CLARO_SUPABASE_PUBLISHABLE_KEY", "sb_secret_x"),
    ],
)
def test_values_that_would_not_work_are_refused(key: str, value: str) -> None:
    _, to_do = complete(FILLED_IN | {key: value}, {})
    assert [line.split(":")[0] for line in to_do] == [key]


def test_the_server_gets_only_what_the_app_needs() -> None:
    values, _ = complete(FILLED_IN, {})
    stored = [parameter("claro", key, values[key]) for key in (*SECRET, *PLAIN)]
    everything = " ".join(str(p["Value"]) for p in stored)
    assert "sb_secret" not in everything
    assert POOLER not in everything
    kinds = {str(p["Name"]).removeprefix("/claro/env/"): p["Type"] for p in stored}
    assert kinds["CLARO_DATABASE_URL"] == kinds["CLARO_APP_SECRET"] == "SecureString"


@pytest.mark.parametrize("value", ["it's", "two\nlines"])
def test_a_value_that_the_server_would_misread_is_refused(value: str) -> None:
    with pytest.raises(SystemExit, match="TAVILY_API_KEY"):
        parameter("claro", "TAVILY_API_KEY", value)


class FakeAws:
    """Stands in for the AWS CLI and reads the request files the way it does."""

    def __init__(self, account_has_stack: bool = True, accepts: int = 99) -> None:
        self.account_has_stack = account_has_stack
        self.accepts = accepts
        self.stored: list[str] = []
        self.files: list[Path] = []

    def __call__(self, command: list[str], **options: Any) -> subprocess.CompletedProcess[str]:
        assert not any(value in " ".join(command) for value in FILLED_IN.values() if len(value) > 5)
        if "put-parameter" not in command:
            return subprocess.CompletedProcess(command, 0 if self.account_has_stack else 254)
        file = Path(command[command.index("--cli-input-json") + 1].removeprefix("file://"))
        assert file.stat().st_mode & 0o077 == 0
        self.files.append(file)
        if len(self.stored) == self.accepts:
            return subprocess.CompletedProcess(command, 252)
        self.stored.append(json.loads(file.read_text())["Name"])
        return subprocess.CompletedProcess(command, 0)


def test_settings_are_stored_and_no_request_file_stays(monkeypatch: pytest.MonkeyPatch) -> None:
    aws = FakeAws()
    monkeypatch.setattr(subprocess, "run", aws)
    store("claro", complete(FILLED_IN, {})[0])
    assert aws.stored == [f"/claro/env/{key}" for key in (*SECRET, *PLAIN)]
    assert not any(file.exists() for file in aws.files)


def test_secrets_go_only_to_the_account_with_the_stack(monkeypatch: pytest.MonkeyPatch) -> None:
    aws = FakeAws(account_has_stack=False)
    monkeypatch.setattr(subprocess, "run", aws)
    with pytest.raises(SystemExit, match="Nothing was stored"):
        store("claro", complete(FILLED_IN, {})[0])
    assert aws.files == []


def test_a_refused_value_stops_the_upload_and_leaves_no_file(monkeypatch: pytest.MonkeyPatch) -> None:
    aws = FakeAws(accepts=2)
    monkeypatch.setattr(subprocess, "run", aws)
    with pytest.raises(SystemExit, match=SECRET[2]):
        store("claro", complete(FILLED_IN, {})[0])
    assert len(aws.stored) == 2
    assert not any(file.exists() for file in aws.files)
