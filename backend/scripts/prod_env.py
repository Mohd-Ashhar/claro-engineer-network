"""Prepare the settings of the deployed app.

python -m scripts.prod_env          writes .env.production. Fill in the lines it names, then run it again.
python -m scripts.prod_env --store  also puts what the server needs into AWS Parameter Store, secrets encrypted.

Values that are already in the file are kept, and no value is printed.
"""

import argparse
import json
import re
import secrets
import subprocess
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
TARGET = ROOT / ".env.production"

# What a person has to look up, and where.
ASKED = {
    "CLARO_PUBLIC_BASE_URL": "The address of the app, for example https://partners.example.com",
    "CLARO_DATABASE_ADMIN_URL": "Supabase: Connect > Session pooler (port 5432), with the database password filled in",
    "CLARO_SUPABASE_PUBLISHABLE_KEY": "Supabase: Project Settings > API Keys > Publishable key",
    "CLARO_SUPABASE_SECRET_KEY": "Supabase: Project Settings > API Keys > Secret key. Only creates users; not deployed",
    "ANTHROPIC_API_KEY": "Copied from .env",
    "TAVILY_API_KEY": "Copied from .env",
}
MADE = {
    "CLARO_ENV": "Filled in by this script",
    "CLARO_APP_SECRET": "Made by this script. Changing it breaks every registration link",
    "CLARO_DB_BACKEND_PASSWORD": "Made by this script. The app's own database user",
    "CLARO_DATABASE_URL": "Derived from CLARO_DATABASE_ADMIN_URL",
    "CLARO_SUPABASE_URL": "Derived from CLARO_DATABASE_ADMIN_URL",
}

# What the server gets. The administrator's connection and the secret key stay on this computer.
SECRET = ("ANTHROPIC_API_KEY", "TAVILY_API_KEY", "CLARO_APP_SECRET", "CLARO_DATABASE_URL")
PLAIN = ("CLARO_ENV", "CLARO_PUBLIC_BASE_URL", "CLARO_SUPABASE_URL")
REGION = "ap-south-1"


class Mistake(Exception):
    """Something a person has to correct in the file."""


def derive(admin_url: str, backend_password: str) -> dict[str, str]:
    """The app's database address and the project's address, from the session pooler's connection string."""
    where = "CLARO_DATABASE_ADMIN_URL"
    if "[" in admin_url:
        raise Mistake(f"{where}: replace [YOUR-PASSWORD] with the database password, without the brackets")
    try:
        parts = urlsplit(admin_url)
        user, host, port = parts.username or "", parts.hostname or "", parts.port
    except ValueError:
        raise Mistake(
            f"{where}: this is not a valid address. A password with special characters must be encoded"
        ) from None
    project = re.fullmatch(r"postgres\.([a-z0-9]{20})", user)
    if not project or not host.endswith(".pooler.supabase.com"):
        raise Mistake(f"{where}: use the connection string of the session pooler. Its user is postgres.<project>")
    if port != 5432:
        raise Mistake(f"{where}: use the session pooler on port 5432. Port 6543 is the transaction pooler")
    ref = project.group(1)
    return {
        "CLARO_DATABASE_URL": f"postgresql://app_backend.{ref}:{backend_password}@{host}:5432/postgres?sslmode=require",
        "CLARO_SUPABASE_URL": f"https://{ref}.supabase.co",
    }


def complete(current: Mapping[str, str], local: Mapping[str, str]) -> tuple[dict[str, str], list[str]]:
    """All values of the file, and what a person still has to do."""
    values = {key: current.get(key, "") for key in (*ASKED, *MADE)}
    for key in ("ANTHROPIC_API_KEY", "TAVILY_API_KEY"):
        values[key] = values[key] or local.get(key, "")
    values["CLARO_ENV"] = "production"
    values["CLARO_APP_SECRET"] = values["CLARO_APP_SECRET"] or secrets.token_urlsafe(48)
    values["CLARO_DB_BACKEND_PASSWORD"] = values["CLARO_DB_BACKEND_PASSWORD"] or secrets.token_urlsafe(24)
    to_do = [f"{key}: {hint}" for key, hint in ASKED.items() if not values[key]]
    if values["CLARO_DATABASE_ADMIN_URL"]:
        try:
            values |= derive(values["CLARO_DATABASE_ADMIN_URL"], values["CLARO_DB_BACKEND_PASSWORD"])
        except Mistake as exc:
            to_do.append(str(exc))
    address = values["CLARO_PUBLIC_BASE_URL"]
    if address and not re.fullmatch(r"https://[a-z0-9.-]+\.[a-z]{2,}", address):
        to_do.append("CLARO_PUBLIC_BASE_URL: write https:// and the host name, with nothing after it")
    if values["CLARO_SUPABASE_PUBLISHABLE_KEY"].startswith("sb_secret_"):
        to_do.append("CLARO_SUPABASE_PUBLISHABLE_KEY: this is the secret key. The browser gets this value")
    return values, to_do


def text(values: Mapping[str, str]) -> str:
    lines = ["# Values of the deployed app. Never commit this file. Made by backend/scripts/prod_env.py", ""]
    for title, group in (("You provide these", ASKED), ("The script provides these", MADE)):
        lines.append(f"# --- {title} ---")
        for key, hint in group.items():
            lines += [f"# {hint}", f"{key}={values[key]}"]
        lines.append("")
    return "\n".join(lines)


def project_problems(url: str, publishable_key: str) -> list[str]:
    """What still has to change in the Supabase project itself."""
    try:
        with httpx.Client(base_url=f"{url}/auth/v1", headers={"apikey": publishable_key}, timeout=15) as client:
            settings = client.get("/settings").raise_for_status().json()
            keys = client.get("/.well-known/jwks.json").raise_for_status().json()["keys"]
    except httpx.HTTPError as exc:
        return [f"Supabase did not accept the publishable key ({type(exc).__name__}). Check the key and the project."]
    problems = []
    if not settings.get("disable_signup"):
        problems.append("Turn off Authentication > Sign In / Providers > Allow new users to sign up.")
    if not keys:
        problems.append("Create an asymmetric key under Project Settings > JWT Keys. The app checks sign-ins with it.")
    return problems


def parameter(stack: str, key: str, value: str) -> dict[str, object]:
    if "'" in value or "\n" in value:
        raise SystemExit(f"{key} contains a quote or a line break, which the server cannot read")
    kind = "SecureString" if key in SECRET else "String"
    return {"Name": f"/{stack}/env/{key}", "Value": value, "Type": kind, "Overwrite": True}


def store(stack: str, values: Mapping[str, str]) -> None:
    # A computer can be signed in to several AWS accounts. Only the right one has this stack.
    found = subprocess.run(
        ["aws", "cloudformation", "describe-stacks", "--region", REGION, "--stack-name", stack], capture_output=True
    )
    if found.returncode != 0:
        raise SystemExit(
            f"This AWS sign-in is not valid or its account has no stack named {stack}. Nothing was stored.\n"
            "Choose the sign-in with AWS_PROFILE, for example: export AWS_PROFILE=name"
        )
    for key in (*SECRET, *PLAIN):
        # Through a file only this user can read, so that no secret shows up in the list of running programs.
        # The AWS CLI does not accept piped input here.
        with tempfile.NamedTemporaryFile("w", suffix=".json") as request:
            json.dump(parameter(stack, key, values[key]), request)
            request.flush()
            done = subprocess.run(
                ["aws", "ssm", "put-parameter", "--region", REGION, "--cli-input-json", f"file://{request.name}"],
                stdout=subprocess.DEVNULL,
            )
        if done.returncode != 0:
            raise SystemExit(f"AWS did not store /{stack}/env/{key}. See its message above. The rest was not stored.")
        print(f"stored /{stack}/env/{key}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--store", action="store_true", help="put the settings into AWS Parameter Store")
    parser.add_argument("--stack", default="claro", help="name of the CloudFormation stack")
    args = parser.parse_args()

    def read(path: Path) -> dict[str, str]:
        return {k: v for k, v in dotenv_values(path).items() if v} if path.exists() else {}

    values, to_do = complete(read(TARGET), read(ROOT / ".env"))
    TARGET.touch(mode=0o600)
    TARGET.chmod(0o600)
    TARGET.write_text(text(values))
    if to_do:
        sys.exit("Fill in these lines of .env.production, then run this again:\n  " + "\n  ".join(to_do))
    if problems := project_problems(values["CLARO_SUPABASE_URL"], values["CLARO_SUPABASE_PUBLISHABLE_KEY"]):
        sys.exit("The Supabase project is not ready:\n  " + "\n  ".join(problems))
    print(".env.production is complete and the Supabase project is ready.")
    if args.store:
        store(args.stack, values)


if __name__ == "__main__":
    main()
