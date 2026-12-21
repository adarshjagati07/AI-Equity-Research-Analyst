"""Structured JSON logs. Every line written during a request carries its request ID."""

import json
import logging
from contextvars import ContextVar
from datetime import UTC, datetime

# A ContextVar, not a global: each concurrent request sees only its own ID.
request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)

# Anything on a record beyond these came from the caller's `extra={...}`.
_STANDARD_ATTRS = logging.makeLogRecord({}).__dict__.keys() | {"message", "color_message"}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": request_id_var.get(),
        }
        entry |= {k: v for k, v in record.__dict__.items() if k not in _STANDARD_ATTRS}
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=level, handlers=[handler], force=True)

    # Uvicorn installs its own plain-text handlers; send its logs through ours instead.
    for name in ("uvicorn", "uvicorn.error"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers.clear()
        uvicorn_logger.propagate = True
    # The request middleware already writes one access line, with the request ID.
    logging.getLogger("uvicorn.access").disabled = True
