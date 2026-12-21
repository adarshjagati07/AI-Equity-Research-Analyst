import json
import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.logging import JsonFormatter
from app.main import app, log_request


@pytest.fixture
def lines(caplog: pytest.LogCaptureFixture) -> pytest.LogCaptureFixture:
    caplog.handler.setFormatter(JsonFormatter())
    caplog.set_level(logging.INFO, logger="app.main")
    return caplog


def _app_line(caplog: pytest.LogCaptureFixture) -> dict:
    parsed = [json.loads(line) for line in caplog.text.splitlines()]
    return next(line for line in parsed if line["logger"] == "app.main")


def test_access_line_is_json_with_the_response_request_id(lines: pytest.LogCaptureFixture) -> None:
    response = TestClient(app).get("/health")

    line = _app_line(lines)
    assert line["request_id"] == response.headers["X-Request-ID"]
    assert (line["method"], line["path"], line["status"]) == ("GET", "/health", 200)
    assert line["duration_ms"] >= 0


def test_unhandled_error_is_logged_with_traceback_and_request_id(
    lines: pytest.LogCaptureFixture,
) -> None:
    failing = FastAPI()
    failing.middleware("http")(log_request)

    @failing.get("/boom")
    async def boom() -> None:
        raise RuntimeError("broken")

    response = TestClient(failing, raise_server_exceptions=False).get("/boom")

    line = _app_line(lines)
    assert response.status_code == 500
    assert line["level"] == "ERROR"
    assert line["request_id"]
    assert "RuntimeError: broken" in line["exception"]
