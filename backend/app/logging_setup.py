"""Structured JSON logs. Every line passes through the redactor before output."""

import json
import logging
import sys
from contextvars import ContextVar
from datetime import UTC, datetime

from app.services.redaction import clean

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)


class RedactingJsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, object] = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": clean(record.getMessage()),
        }
        if request_id := request_id_var.get():
            entry["request_id"] = request_id
        if record.exc_info:
            entry["error"] = clean(self.formatException(record.exc_info))
        return json.dumps(entry, ensure_ascii=False)


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(RedactingJsonFormatter())
    logging.basicConfig(level=level, handlers=[handler], force=True)
    for name in ("uvicorn", "uvicorn.access", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
    # These log full request URLs at INFO. The address of a registration page contains its token.
    for name in ("httpx", "httpcore", "httpx2", "httpcore2", "anthropic", "uvicorn.access"):
        logging.getLogger(name).setLevel(logging.WARNING)
