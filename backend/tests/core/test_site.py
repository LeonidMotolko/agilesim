"""The all-in-one site: the API under /api, the frontend everywhere else."""

import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agilesim.config import get_settings
from agilesim.live import listener as live_listener
from agilesim.live.listener import LiveListener
from agilesim.main import create_app
from agilesim.site import build_site


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text('<div id="root"></div>')
    (tmp_path / "assets" / "app-1a2b3c.js").write_text("console.log('app')")
    return TestClient(build_site(create_app(), tmp_path))


def test_the_root_opens_the_app_and_is_never_cached(client: TestClient) -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert '<div id="root">' in response.text
    assert response.headers["cache-control"] == "no-cache"


def test_bundle_files_are_cached_for_ever(client: TestClient) -> None:
    response = client.get("/assets/app-1a2b3c.js")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "public, max-age=31536000, immutable"


def test_a_route_of_the_app_opens_the_app(client: TestClient) -> None:
    response = client.get("/sessions/some-id")

    assert response.status_code == 200
    assert '<div id="root">' in response.text
    assert response.headers["cache-control"] == "no-cache"


def test_a_missing_bundle_file_is_not_found(client: TestClient) -> None:
    assert client.get("/assets/missing.js").status_code == 404


def test_the_api_answers_under_the_api_prefix(client: TestClient) -> None:
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_the_api_documentation_is_served_under_the_api_prefix(client: TestClient) -> None:
    assert client.get("/api/docs").status_code == 200
    assert client.get("/api/openapi.json").status_code == 200


def test_an_unknown_api_route_is_a_json_error_not_the_app(client: TestClient) -> None:
    response = client.get("/api/v1/nothing-here")

    assert response.status_code == 404
    assert "application/json" in response.headers["content-type"]


def test_pages_get_a_content_security_policy_and_the_api_does_not(client: TestClient) -> None:
    page = client.get("/sessions/some-id")
    asset = client.get("/assets/app-1a2b3c.js")
    api = client.get("/api/health")

    policy = page.headers["content-security-policy"]
    assert "script-src 'self'" in policy
    assert "frame-ancestors 'none'" in policy
    assert "https:" not in policy  # nothing comes from another server
    assert page.headers["strict-transport-security"] == "max-age=31536000"
    assert "content-security-policy" in asset.headers
    assert "content-security-policy" not in api.headers
    for response in (page, asset, api):
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["x-frame-options"] == "DENY"
        assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    # The API mounted in the site adds its own headers too: each header appears once.
    assert len(api.headers.get_list("x-content-type-options")) == 1


def test_the_api_alone_sends_the_common_security_headers() -> None:
    response = TestClient(create_app()).get("/health")

    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["permissions-policy"] == "camera=(), microphone=(), geolocation=()"
    assert "content-security-policy" not in response.headers


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> list[LiveListener]:
    """Listeners started by a lifespan; they wait instead of connecting to a database."""
    listeners: list[LiveListener] = []

    async def run_until_cancelled(self: LiveListener) -> None:
        listeners.append(self)
        await asyncio.Event().wait()

    settings = get_settings().model_copy(
        update={"database_url": "postgresql://app@db/agilesim", "live_enabled": True}
    )
    monkeypatch.setattr(LiveListener, "run", run_until_cancelled)
    monkeypatch.setattr(live_listener, "get_settings", lambda: settings)
    return listeners


def test_the_site_starts_the_live_listener_of_the_mounted_api_once(
    tmp_path: Path, started: list[LiveListener]
) -> None:
    (tmp_path / "index.html").write_text('<div id="root"></div>')

    with TestClient(build_site(create_app(), tmp_path)) as client:
        assert client.get("/api/health").status_code == 200
        assert live_listener.control.running

    assert len(started) == 1
    assert not live_listener.control.running  # stopped with the site


def test_the_api_alone_starts_the_live_listener(started: list[LiveListener]) -> None:
    with TestClient(create_app()) as client:
        assert client.get("/health").status_code == 200
        assert live_listener.control.running

    assert len(started) == 1
    assert not live_listener.control.running
