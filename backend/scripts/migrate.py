"""Apply SQL migrations and the LangGraph checkpoint tables.

Connects only to CLARO_DATABASE_ADMIN_URL. A non-local host needs --remote, and a database that
holds tables of something else is refused, so this cannot change another project by accident.
"""

import argparse
import hashlib
import os
import sys
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "supabase" / "migrations"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "host.docker.internal"}


def refuse_other_project(conn: psycopg.Connection) -> None:
    row = conn.execute(
        "select to_regnamespace('claro_meta') is null and exists (select from pg_tables where schemaname = 'public')"
    ).fetchone()
    if row and row[0]:
        raise SystemExit("This database already has tables that this project did not create. Nothing was changed.")


def apply_migrations(conn: psycopg.Connection, directory: Path = MIGRATIONS) -> list[str]:
    refuse_other_project(conn)
    conn.execute("create schema if not exists claro_meta")
    conn.execute(
        "create table if not exists claro_meta.schema_migrations ("
        " name text primary key, checksum text not null, applied_at timestamptz not null default now())"
    )
    rows = conn.execute("select name, checksum from claro_meta.schema_migrations").fetchall()
    applied: dict[str, str] = {name: checksum for name, checksum in rows}
    done: list[str] = []
    for path in sorted(directory.glob("*.sql")):
        body = path.read_text()
        checksum = hashlib.sha256(body.encode()).hexdigest()
        if path.name in applied:
            if applied[path.name] != checksum:
                raise SystemExit(f"{path.name} changed after it was applied; add a new migration instead")
            continue
        with conn.transaction():
            conn.execute(body)  # type: ignore[arg-type]
            conn.execute(
                "insert into claro_meta.schema_migrations (name, checksum) values (%s, %s)", (path.name, checksum)
            )
        done.append(path.name)
    return done


def setup_checkpoints(url: str) -> None:
    """LangGraph manages its own tables; keep them out of the public schema."""
    with psycopg.connect(url, autocommit=True, prepare_threshold=None, row_factory=dict_row) as conn:
        # Not a connection option, because the pooler of hosted Supabase may drop those.
        conn.execute("set search_path to langgraph")
        PostgresSaver(conn).setup()  # type: ignore[arg-type]
        conn.execute("grant select, insert, update, delete on all tables in schema langgraph to app_backend")


def set_backend_password(conn: psycopg.Connection, password: str) -> None:
    conn.execute(sql.SQL("alter role app_backend login password {}").format(sql.Literal(password)))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--remote", action="store_true", help="allow a host that is not this machine")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    args = parser.parse_args()
    if not load_dotenv(args.env_file, override=True):
        sys.exit(f"{args.env_file} does not exist or is empty")
    url = os.environ.get("CLARO_DATABASE_ADMIN_URL", "")
    password = os.environ.get("CLARO_DB_BACKEND_PASSWORD", "")
    if not url or not password:
        sys.exit(f"Set CLARO_DATABASE_ADMIN_URL and CLARO_DB_BACKEND_PASSWORD in {args.env_file}")
    host = str(conninfo_to_dict(url).get("host", ""))
    if host not in LOCAL_HOSTS and not args.remote:
        sys.exit(f"{host} is not local. Re-run with --remote if this is the Claro project.")
    print(f"target: {host}")
    with psycopg.connect(url, autocommit=True, prepare_threshold=None) as conn:
        done = apply_migrations(conn)
        set_backend_password(conn, password)
    setup_checkpoints(url)
    print("applied:", ", ".join(done) if done else "nothing new")


if __name__ == "__main__":
    main()
