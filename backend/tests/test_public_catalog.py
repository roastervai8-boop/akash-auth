"""The public application catalog shown on the login page."""

from datetime import datetime, timezone

from httpx import AsyncClient
from sqlalchemy import select

from app.db import get_session_factory
from app.models import Admin, Application
from tests.conftest import seed_admin


async def _add_app(app_id: str, name: str, active: bool = True) -> None:
    async with get_session_factory()() as db:
        admin = (await db.execute(select(Admin))).scalars().first()
        db.add(
            Application(
                app_id=app_id,
                name=name,
                owner_admin_id=admin.id,
                version="1.0.0",
                is_active=active,
                created_at=datetime.now(timezone.utc),
            )
        )
        await db.commit()


async def test_public_catalog_lists_active_apps(client: AsyncClient) -> None:
    await seed_admin()
    await _add_app("app_aaa", "BYPASS UID")
    await _add_app("app_bbb", "Retired App", active=False)

    res = await client.get("/api/public/applications")
    assert res.status_code == 200
    data = res.json()
    assert [row["app_id"] for row in data] == ["app_aaa"]
    assert data[0]["name"] == "BYPASS UID"
    assert data[0]["version"] == "1.0.0"


async def test_public_catalog_never_leaks_secrets(client: AsyncClient) -> None:
    await seed_admin()
    await _add_app("app_aaa", "BYPASS UID")
    res = await client.get("/api/public/applications")
    assert res.status_code == 200
    for row in res.json():
        assert set(row.keys()) == {"app_id", "name", "version"}
