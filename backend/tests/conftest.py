"""Settings for every test. Set before any application module is imported."""

import os
from pathlib import Path

from dotenv import dotenv_values

WORKER = os.environ.get("PYTEST_XDIST_WORKER", "main")
TEST_DATABASE = f"claro_test_{WORKER}"
_local = dotenv_values(Path(__file__).resolve().parents[2] / ".env")
BACKEND_PASSWORD = _local.get("CLARO_DB_BACKEND_PASSWORD") or "test-only"
DATABASE_HOST = "127.0.0.1:55322"

os.environ.update(
    CLARO_ENV="test",
    CLARO_LOG_LEVEL="WARNING",
    CLARO_DATABASE_URL=f"postgresql://app_backend:{BACKEND_PASSWORD}@{DATABASE_HOST}/{TEST_DATABASE}",
    CLARO_SUPABASE_URL="http://supabase.test",
    CLARO_APP_SECRET="test-secret-test-secret-test-secret-test",
    CLARO_PUBLIC_BASE_URL="http://localhost:3100",
    ANTHROPIC_API_KEY="",
    TAVILY_API_KEY="",
)
