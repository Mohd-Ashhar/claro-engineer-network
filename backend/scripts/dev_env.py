"""Create .env and frontend/.env.local for the local Supabase stack.

Existing values are kept, so API keys you have added are never overwritten.
"""

import re
import secrets
import subprocess
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
ENV = ROOT / ".env"


def supabase_status() -> dict[str, str]:
    output = subprocess.run(
        ["supabase", "status", "-o", "env"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout
    return dict(re.findall(r'^(\w+)="?([^"\n]*)"?$', output, re.MULTILINE))


def main() -> None:
    status = supabase_status()
    current = {k: v for k, v in dotenv_values(ENV).items() if v} if ENV.exists() else {}
    password = current.get("CLARO_DB_BACKEND_PASSWORD") or secrets.token_urlsafe(24)
    generated = {
        "CLARO_APP_SECRET": secrets.token_urlsafe(48),
        "CLARO_DB_BACKEND_PASSWORD": password,
        "CLARO_DATABASE_URL": f"postgresql://app_backend:{password}@127.0.0.1:55322/postgres",
        "CLARO_SUPABASE_PUBLISHABLE_KEY": status.get("PUBLISHABLE_KEY") or status["ANON_KEY"],
        "CLARO_SUPABASE_SECRET_KEY": status.get("SECRET_KEY") or status["SERVICE_ROLE_KEY"],
    }
    lines = []
    for line in (ROOT / ".env.example").read_text().splitlines():
        match = re.match(r"^([A-Z_]+)=(.*)$", line)
        if match:
            key, default = match.groups()
            line = f"{key}={current.get(key) or generated.get(key) or default}"
        lines.append(line)
    known = {m.group(1) for m in (re.match(r"^([A-Z_]+)=", line) for line in lines) if m}
    lines += [f"{k}={v}" for k, v in current.items() if k not in known]
    ENV.write_text("\n".join(lines) + "\n")
    ENV.chmod(0o600)

    values = dotenv_values(ENV)
    frontend = ROOT / "frontend" / ".env.local"
    frontend.write_text(
        f"NEXT_PUBLIC_SUPABASE_URL={values['CLARO_SUPABASE_URL']}\n"
        f"NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY={values['CLARO_SUPABASE_PUBLISHABLE_KEY']}\n"
        "CLARO_API_INTERNAL_URL=http://127.0.0.1:8155\n"
    )
    print("wrote .env and frontend/.env.local")
    for key in ("ANTHROPIC_API_KEY", "TAVILY_API_KEY"):
        print(f"{key}: {'set' if values.get(key) else 'missing, add it to .env'}")


if __name__ == "__main__":
    main()
