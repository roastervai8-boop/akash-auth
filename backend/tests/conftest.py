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


async def login_payload(client: AsyncClient, email: str, password: str, totp_code: str | None = None) -> dict:
    """Full login body including a fresh server-signed challenge."""
    challenge = await client.get("/api/auth/challenge")
    assert challenge.status_code == 200, challenge.text
    data = challenge.json()
    body = {
        "email": email,
        "password": password,
        "challenge": data["challenge"],
        "challenge_expires_at": data["expires_at"],
        "challenge_sig": data["challenge_sig"],
    }
    if totp_code is not None:
        body["totp_code"] = totp_code
    return body


async def admin_login(client: AsyncClient, email: str = "admin@akash.auth", password: str = "StrongAdminPass123!") -> dict:
    response = await client.post("/api/auth/login", json=await login_payload(client, email, password))
    assert response.status_code == 200, response.text
    return response.json()


async def admin_headers(client: AsyncClient) -> dict[str, str]:
    await seed_admin()
    result = await admin_login(client)
    return {"Authorization": f"Bearer {result['access_token']}"}
