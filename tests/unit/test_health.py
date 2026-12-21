from importlib.metadata import version

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_returns_status_and_version() -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": version("ai-equity-research-analyst")}


def test_each_response_has_its_own_request_id() -> None:
    first = client.get("/health").headers["X-Request-ID"]
    second = client.get("/health").headers["X-Request-ID"]

    assert first != second


def test_client_cannot_choose_the_request_id() -> None:
    response = client.get("/health", headers={"X-Request-ID": "spoofed"})

    assert response.headers["X-Request-ID"] != "spoofed"
