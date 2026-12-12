from fastapi.testclient import TestClient

from ledgerlens import __version__
from ledgerlens.core.config import Settings
from ledgerlens.main import create_app


def make_client() -> TestClient:
    # Pin everything the assertions depend on, and ignore backend/.env, so local overrides
    # cannot change test outcomes.
    settings = Settings(
        _env_file=None,
        environment="test",
        log_json=False,
        cors_origins=["http://localhost:3000"],
    )
    return TestClient(create_app(settings))


def test_health_returns_ok() -> None:
    response = make_client().get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__}


def test_cors_allows_configured_frontend_origin() -> None:
    response = make_client().get("/api/health", headers={"Origin": "http://localhost:3000"})

    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"


def test_cors_rejects_unknown_origin() -> None:
    response = make_client().get("/api/health", headers={"Origin": "https://evil.example"})

    assert "access-control-allow-origin" not in response.headers
