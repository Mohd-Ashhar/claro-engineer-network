"""FastAPI application."""

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.v1 import router as v1_router
from app.config import get_settings
from app.db import get_engine
from app.errors import install_error_handlers
from app.logging_setup import configure_logging, request_id_var

logger = logging.getLogger("claro.http")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    configure_logging(get_settings().log_level)
    yield
    await get_engine().dispose()


async def _check_database() -> None:
    async with get_engine().connect() as connection:
        # Fails if the database is down, migrations are missing or grants are wrong.
        await connection.execute(text("select 1 from public.budget_pools where name = 'global'"))
        await connection.execute(text("select 1 from langgraph.checkpoints limit 1"))


async def _check_auth() -> None:
    async with httpx.AsyncClient(timeout=3) as client:
        response = await client.get(get_settings().jwks_url)
        response.raise_for_status()
        if not response.json().get("keys"):
            raise RuntimeError("no signing keys published")


def create_app() -> FastAPI:
    production = get_settings().env == "production"
    app = FastAPI(
        title="Claro Engineer Network API",
        version="1.0.0",
        lifespan=lifespan,
        docs_url=None if production else "/docs",
        redoc_url=None,
        openapi_url=None if production else "/openapi.json",
    )
    install_error_handlers(app)

    @app.middleware("http")
    async def request_context(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        request_id = uuid4().hex
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
            response.headers["X-Request-ID"] = request_id
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers.setdefault("Cache-Control", "no-store")
            route = request.scope.get("route")
            # The route template, not the URL: join links carry a token in the path.
            logger.info(
                "%s %s %s %.0fms",
                request.method,
                getattr(route, "path", "unmatched"),
                response.status_code,
                (time.perf_counter() - started) * 1000,
            )
            return response
        finally:
            request_id_var.reset(token)

    @app.get("/health", tags=["system"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready", tags=["system"])
    async def ready() -> JSONResponse:
        names = ("database", "auth")
        results = await asyncio.gather(_check_database(), _check_auth(), return_exceptions=True)
        for name, result in zip(names, results, strict=True):
            if isinstance(result, BaseException):
                logger.error("readiness: %s failed: %s", name, type(result).__name__)
        checks = {n: "failed" if isinstance(r, BaseException) else "ok" for n, r in zip(names, results, strict=True)}
        healthy = all(v == "ok" for v in checks.values())
        return JSONResponse(
            {"status": "ready" if healthy else "not_ready", "checks": checks}, status_code=200 if healthy else 503
        )

    app.include_router(v1_router)
    return app


app = create_app()
