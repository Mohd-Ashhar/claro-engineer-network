"""Fail if a staged change contains a secret.

Looks for the values in the local .env files as well as known key formats.
Usage: python -m scripts.check_secrets
"""

import re
import subprocess
import sys
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
PATTERNS = re.compile(
    r"sk-ant-[\w-]{8}|tvly-[\w-]{8}|sb_secret_\w{8}|gh[pousr]_\w{20}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*KEY"
)
PRIVATE_NAME = re.compile(r"SECRET|PASSWORD|API_KEY")


def main() -> None:
    diff = subprocess.run(["git", "diff", "--cached"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    added = [line for line in diff.splitlines() if line.startswith("+")]
    values = {k: v for k, v in dotenv_values(ROOT / ".env").items() if v and PRIVATE_NAME.search(k)}
    logins = ROOT / ".env.local-users"
    if logins.exists():
        values |= dict(line.split(" ", 1) for line in logins.read_text().splitlines() if " " in line)

    problems = {f"value of {name}" for name, value in values.items() if any(value in line for line in added)}
    problems |= {"a known key format" for line in added if PATTERNS.search(line)}
    if problems:
        sys.exit("staged changes contain: " + ", ".join(sorted(problems)))
    print(f"no secrets in {len(added)} added lines")


if __name__ == "__main__":
    main()
