"""FastAPI entry point."""

import logging
import time
from collections.abc import Awaitable, Callable
from importlib.metadata import version
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from pydantic import BaseModel

from app.core.config import get_settings
from app.core.logging import configure_logging, request_id_var

configure_logging(get_settings().log_level)
logger = logging.getLogger(__name__)

app = FastAPI(title="AI Equity Research Analyst", version=version("ai-equity-research-analyst"))


@app.middleware("http")
async def log_request(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    # Always generated here: a client-supplied ID could collide with or fake another request's.
    request_id = uuid4().hex
    token = request_id_var.set(request_id)
    http = {"method": request.method, "path": request.url.path}
    start = time.perf_counter()
    try:
        response = await call_next(request)
        http["status"] = response.status_code
        http["duration_ms"] = round((time.perf_counter() - start) * 1000, 2)
        logger.info("request completed", extra=http)
        response.headers["X-Request-ID"] = request_id
        return response
    except Exception:
        logger.exception("request failed", extra=http)
        raise
    finally:
        request_id_var.reset(token)


class Health(BaseModel):
    status: str
    version: str


@app.get("/health")
async def health() -> Health:
    """Liveness only: the process is up. It does not check the database."""
    return Health(status="ok", version=app.version)
