"""GET /api/status - the live half of Deploy Status.

The baked snapshot is taken before the push, so GitHub and Render read one
version behind. The endpoint must report what is actually running, degrade to a
labelled fallback when GitHub cannot be reached, never require a login, and
leave Netlify to the panel that is being served from it.
"""

import pytest
from httpx import AsyncClient

from app.config import settings
from app.routers import status as status_router
from app.version import API_VERSION

HEAD_COMMIT = {
    "sha": "abc1234567890abcdef1234567890abcdef123456",
    "commit": {
        "message": "auto: v9.9.9\n\nbody",
        "committer": {"date": "2026-12-23T10:00:00Z"},
    },
}


@pytest.fixture(autouse=True)
def _isolated_probe(monkeypatch: pytest.MonkeyPatch):
    """No test may reach GitHub, and no cached probe may leak into the next one."""
    status_router._cache.update({"at": 0.0, "github": None, "render": None})
    monkeypatch.delenv("RENDER_GIT_COMMIT", raising=False)
    monkeypatch.delenv("DEPLOY_GIT_COMMIT", raising=False)
    yield
    status_router._cache.update({"at": 0.0, "github": None, "render": None})


def _stub_github(monkeypatch: pytest.MonkeyPatch, payload: object) -> list[str]:
    calls: list[str] = []

    async def fake(path: str):
        calls.append(path)
        return payload

    monkeypatch.setattr(status_router, "_github_json", fake)
    return calls


async def test_status_is_public(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_github(monkeypatch, [HEAD_COMMIT])
    res = await client.get("/api/status")
    assert res.status_code == 200, res.text
    assert "authorization" not in res.request.headers


async def test_status_reports_the_live_github_head(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stub_github(monkeypatch, [HEAD_COMMIT])
    data = (await client.get("/api/status")).json()

    assert data["github"]["version"] == "9.9.9"
    assert data["github"]["sha"] == "abc1234"
    assert data["github"]["message"] == "auto: v9.9.9"
    assert data["github"]["deployed_at"] == "2026-12-23T10:00:00Z"
    assert data["github"]["source"] == "live"
    assert data["github"]["online"] is True


async def test_render_reports_the_running_build(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_github(monkeypatch, [HEAD_COMMIT])
    data = (await client.get("/api/status")).json()

    assert data["version"] == API_VERSION
    assert data["render"]["version"] == API_VERSION
    assert data["render"]["online"] is True
    # No commit baked into the environment: the timestamp is container start.
    assert data["render"]["source"] == "boot"
    assert data["render"]["deployed_at"]


async def test_render_deploy_time_comes_from_the_deployed_commit(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RENDER_GIT_COMMIT", HEAD_COMMIT["sha"])
    _stub_github(monkeypatch, [HEAD_COMMIT])
    data = (await client.get("/api/status")).json()

    assert data["render"]["source"] == "live"
    assert data["render"]["deployed_at"] == "2026-12-23T10:00:00Z"
    assert data["render"]["sha"] == "abc1234"


async def test_status_degrades_instead_of_failing(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stub_github(monkeypatch, None)
    res = await client.get("/api/status")
    assert res.status_code == 200, res.text
    data = res.json()

    assert data["github"]["source"] == "build"
    assert data["github"]["online"] is False
    assert data["github"]["deployed_at"] is None
    # the API still knows its own build marker
    assert data["github"]["version"] == API_VERSION


async def test_netlify_is_left_to_the_panel(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_github(monkeypatch, [HEAD_COMMIT])
    data = (await client.get("/api/status")).json()

    assert data["netlify"] == {
        "version": None,
        "deployed_at": None,
        "sha": None,
        "message": None,
        "online": True,
        "source": "panel",
    }


async def test_probe_is_cached_between_requests(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _stub_github(monkeypatch, [HEAD_COMMIT])
    await client.get("/api/status")
    after_first = len(calls)
    for _ in range(4):
        await client.get("/api/status")
    assert len(calls) == after_first >= 1


async def test_status_carries_no_secret(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_github(monkeypatch, [HEAD_COMMIT])
    body = (await client.get("/api/status")).text

    for secret in (
        settings.jwt_secret,
        settings.app_secret_master_key,
        settings.database_url,
    ):
        assert secret not in body
    assert "password" not in body.lower()


async def test_status_reports_the_expected_migration(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """The panel must be able to see a migration that failed on the server."""
    _stub_github(monkeypatch, [HEAD_COMMIT])
    data = (await client.get("/api/status")).json()

    assert data["migrations"]["expected"] == "0008_key_paused_status"
    assert data["migrations"]["expected"] == status_router._expected_revision()
    # this database was built by create_all, so nothing is stamped and the
    # panel has to be told the schema is not confirmed rather than shown as ok
    assert data["migrations"]["applied"] is None
    assert data["migrations"]["up_to_date"] is False


async def test_status_marks_a_current_schema(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_github(monkeypatch, [HEAD_COMMIT])

    async def stamped():
        return status_router.MigrationStatus(
            applied="0008_key_paused_status", expected="0008_key_paused_status", up_to_date=True
        )

    monkeypatch.setattr(status_router, "_migrations", stamped)
    data = (await client.get("/api/status")).json()
    assert data["migrations"] == {
        "applied": "0008_key_paused_status",
        "expected": "0008_key_paused_status",
        "up_to_date": True,
    }
