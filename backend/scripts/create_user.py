"""Create an internal user through the Supabase admin API.

Usage: python -m scripts.create_user EMAIL ROLE "Full name" [--env-file ../.env.production]
The password is read from CLARO_NEW_USER_PASSWORD, or generated and printed once.
"""

import argparse
import os
import secrets
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("email")
    parser.add_argument("role", choices=["admin", "operations_manager", "reviewer"])
    parser.add_argument("full_name")
    parser.add_argument("--env-file", type=Path, default=Path(__file__).resolve().parents[2] / ".env")
    args = parser.parse_args()
    if not load_dotenv(args.env_file, override=True):
        sys.exit(f"{args.env_file} does not exist or is empty")
    url, key = os.environ["CLARO_SUPABASE_URL"], os.environ["CLARO_SUPABASE_SECRET_KEY"]
    supplied = os.environ.get("CLARO_NEW_USER_PASSWORD")
    password = supplied or secrets.token_urlsafe(18)
    response = httpx.post(
        f"{url}/auth/v1/admin/users",
        headers={"apikey": key, "Authorization": f"Bearer {key}"},
        json={
            "email": args.email,
            "password": password,
            "email_confirm": True,
            "app_metadata": {"claro_role": args.role},
            "user_metadata": {"full_name": args.full_name},
        },
        timeout=15,
    )
    if response.status_code == 422 and "already" in response.text:
        sys.exit(f"{args.email} already exists")
    response.raise_for_status()
    print(f"created {args.email} as {args.role} in {url}")
    if not supplied:
        print(f"password (shown once): {password}")


if __name__ == "__main__":
    main()
