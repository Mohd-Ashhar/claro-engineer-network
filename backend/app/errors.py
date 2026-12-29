"""Error type, database error translation and response handlers."""

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError
from starlette.exceptions import HTTPException

from app.logging_setup import request_id_var
from app.services.redaction import redact_text

logger = logging.getLogger(__name__)


class AppError(Exception):
    def __init__(self, status: int, code: str, message: str, details: Any = None) -> None:
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


def not_found(what: str) -> AppError:
    return AppError(404, "not_found", f"{what} not found")


def require_no_contact_details(*texts: str | None) -> None:
    """For text that people type. It is refused rather than changed behind their back."""
    if any(redact_text(t)[1] for t in texts if t):
        raise AppError(422, "contact_info_rejected", "Remove phone numbers, email addresses and personal names.")


# Errors raised by the database rules in 0009_integrity.sql and 0014_campaign_content.sql.
_DATABASE_RULES: dict[str, tuple[int, str]] = {
    "reward_limit_exceeded": (422, "Combined reward per engineer cannot exceed ₹1,000."),
    "budget_exceeded": (409, "This campaign would exceed the shared ₹50,000 budget."),
    "budget_pools_within_limit": (409, "This campaign would exceed the shared ₹50,000 budget."),
    "stale_version": (409, "The campaign changed after you opened it. Review the latest version."),
    "invalid_transition": (409, "That action is not allowed in the campaign's current status."),
    "offer_missing": (422, "Add at least one offer before approval."),
    "offer_locked": (409, "Offers cannot change after a campaign has been decided."),
    "campaign_locked": (409, "A campaign cannot change after it has been decided."),
    "campaign_has_problems": (409, "Solve the open problems of this campaign first."),
    "campaign_not_found": (404, "Campaign not found."),
    "campaign_not_approved": (409, "This campaign is not open for registration."),
    "reviewer_not_permitted": (403, "Your role cannot approve campaigns."),
    "contact_info_rejected": (422, "Remove phone numbers and email addresses from this text."),
}


def translate_db_error(exc: DBAPIError) -> AppError | None:
    diag = getattr(exc.orig, "diag", None)
    for key in (getattr(diag, "message_primary", None), getattr(diag, "constraint_name", None)):
        if key in _DATABASE_RULES:
            status, message = _DATABASE_RULES[key]
            return AppError(status, key, message)
    return None


def _response(status: int, code: str, message: str, details: Any = None) -> JSONResponse:
    error = {"code": code, "message": message, "request_id": request_id_var.get()}
    if details is not None:
        error["details"] = details
    return JSONResponse(status_code=status, content={"success": False, "error": error})


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        return _response(exc.status, exc.code, exc.message, exc.details)

    @app.exception_handler(DBAPIError)
    async def _db_error(_: Request, exc: DBAPIError) -> JSONResponse:
        if known := translate_db_error(exc):
            return _response(known.status, known.code, known.message)
        logger.error("database error: %s", type(exc.orig).__name__, exc_info=exc)
        return _response(500, "internal_error", "Something went wrong. Quote the request ID when reporting it.")

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        # The submitted value is left out: it may be personal data.
        details = [{"field": ".".join(str(p) for p in e["loc"][1:]), "problem": e["msg"]} for e in exc.errors()]
        return _response(422, "invalid_request", "Some fields need attention.", details)

    @app.exception_handler(HTTPException)
    async def _http(_: Request, exc: HTTPException) -> JSONResponse:
        return _response(exc.status_code, "http_error", str(exc.detail))

    @app.exception_handler(Exception)
    async def _unexpected(_: Request, exc: Exception) -> JSONResponse:
        logger.error("unhandled error", exc_info=exc)
        return _response(500, "internal_error", "Something went wrong. Quote the request ID when reporting it.")
