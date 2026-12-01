"""Test fixtures using an in-memory SQLite database."""

import os

os.environ.setdefault("ENVIRONMENT", "development")
os.environ.setdefault("JWT_SECRET", "test-jwt-secret-at-least-32-characters-long")
os.environ.setdefault("APP_SECRET_MASTER_KEY", "test-master-secret-at-least-32-characters-long")
os.environ.setdefault("RATE_LIMIT_PER_MINUTE", "10000")

import pytest
from httpx import ASGITransport, AsyncClient

from app.db import Base, get_session_factory, init_engine
from app.main import app
from app.models import Admin
from app.antitamper import reset_antitamper
from app.rate_limit import reset_rate_limits
from app.security import hash_password


@pytest.fixture
async def client():
    engine = init_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    reset_rate_limits()
    reset_antitamper()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as test_client:
        yield test_client
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


async def seed_admin() -> None:
    async with get_session_factory()() as db:
        db.add(
            Admin(
                email="admin@akash.auth",
                password_hash=hash_password("StrongAdminPass123!"),
                is_active=True,
            )
        )
        await db.commit()


async def admin_headers(client: AsyncClient) -> dict[str, str]:
    await seed_admin()
    response = await client.post(
        "/api/auth/login",
        json={"email": "admin@akash.auth", "password": "StrongAdminPass123!"},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}
