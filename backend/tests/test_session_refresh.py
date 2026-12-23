"""Silent session renewal: the panel never asks for the password again while
the long session window (sexp) is open, but logout/revocation still kill it."""

import time

from httpx import AsyncClient
from jose import jwt

from app.config import settings
from app.security import create_access_token
from tests.conftest import admin_login, login_payload, seed_admin


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _expired(token: str) -> str:
    """Re-sign the same claims with exp in the past (signature stays valid)."""
    claims = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"], issuer="akash-auth")
    claims["exp"] = int(time.time()) - 60
    return jwt.encode(claims, settings.jwt_secret, algorithm="HS256")


async def test_login_token_carries_long_session_window(client: AsyncClient) -> None:
    await seed_admin()
    res = await client.post(
        "/api/auth/login",
        json=await login_payload(client, "admin@akash.auth", "StrongAdminPass123!"),
    )
    assert res.status_code == 200, res.text
    claims = jwt.decode(
        res.json()["access_token"], settings.jwt_secret, algorithms=["HS256"], issuer="akash-auth"
    )
    assert claims["sexp"] > claims["exp"] > time.time()
    assert claims["sexp"] > time.time() + 29 * 24 * 3600


async def test_expired_access_token_is_refreshed_without_password(client: AsyncClient) -> None:
    await seed_admin()
    token = (await admin_login(client))["access_token"]
    stale = _expired(token)

    # The stale token itself is dead on normal endpoints...
    assert (await client.get("/api/auth/me", headers=_bearer(stale))).status_code == 401
    # ...but /auth/refresh trades it for a fresh one inside the sexp window.
    refreshed = await client.post("/api/auth/refresh", headers=_bearer(stale))
    assert refreshed.status_code == 200, refreshed.text
    new_token = refreshed.json()["access_token"]
    assert new_token != stale
    me = await client.get("/api/auth/me", headers=_bearer(new_token))
    assert me.status_code == 200
    assert me.json()["email"] == "admin@akash.auth"


async def test_refresh_is_refused_after_logout(client: AsyncClient) -> None:
    await seed_admin()
    token = (await admin_login(client))["access_token"]
    assert (await client.post("/api/auth/logout", headers=_bearer(token))).status_code == 200
    # Even with the access exp moved into the past, the revoked jti stays dead.
    stale = _expired(token)
    res = await client.post("/api/auth/refresh", headers=_bearer(stale))
    assert res.status_code == 401
    assert res.json()["detail"] == "Token revoked"


async def test_refresh_refused_after_session_window_closes(client: AsyncClient) -> None:
    await seed_admin()
    token = (await admin_login(client))["access_token"]
    claims = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"], issuer="akash-auth")
    claims["exp"] = int(time.time()) - 60
    claims["sexp"] = int(time.time()) - 10
    closed = jwt.encode(claims, settings.jwt_secret, algorithm="HS256")
    res = await client.post("/api/auth/refresh", headers=_bearer(closed))
    assert res.status_code == 401


async def test_refresh_refused_for_forged_token(client: AsyncClient) -> None:
    await seed_admin()
    # A token signed with the wrong key must never be exchanged.
    forged = jwt.encode(
        {"sub": "00000000-0000-0000-0000-000000000000", "exp": 0, "sexp": int(time.time()) + 3600,
         "iss": "akash-auth", "jti": "x"},
        "not-the-real-secret-not-the-real-secret",
        algorithm="HS256",
    )
    res = await client.post("/api/auth/refresh", headers=_bearer(forged))
    assert res.status_code == 401


async def test_refresh_works_through_gateway_header(client: AsyncClient) -> None:
    """WorkBuddy's gateway rewrites Authorization; X-Akash-Token must work too."""
    await seed_admin()
    token = (await admin_login(client))["access_token"]
    stale = _expired(token)
    res = await client.post("/api/auth/refresh", headers={"X-Akash-Token": stale})
    assert res.status_code == 200, res.text
    assert res.json()["access_token"]


async def test_expired_token_without_sexp_is_not_refreshable(client: AsyncClient) -> None:
    """Tokens minted before the sexp claim existed cannot be renewed."""
    await seed_admin()
    token = (await admin_login(client))["access_token"]
    claims = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"], issuer="akash-auth")
    claims.pop("sexp", None)
    claims["exp"] = int(time.time()) - 60
    legacy = jwt.encode(claims, settings.jwt_secret, algorithm="HS256")
    res = await client.post("/api/auth/refresh", headers=_bearer(legacy))
    assert res.status_code == 401


async def test_refresh_issues_a_token_with_a_fresh_session_window(client: AsyncClient) -> None:
    await seed_admin()
    token = (await admin_login(client))["access_token"]
    stale = _expired(token)
    refreshed = (await client.post("/api/auth/refresh", headers=_bearer(stale))).json()
    claims = jwt.decode(
        refreshed["access_token"], settings.jwt_secret, algorithms=["HS256"], issuer="akash-auth"
    )
    assert claims["sexp"] > time.time() + 29 * 24 * 3600
    assert claims["exp"] > time.time()
    # A token created directly also carries the claim.
    direct = create_access_token(claims["sub"])
    direct_claims = jwt.decode(direct, settings.jwt_secret, algorithms=["HS256"], issuer="akash-auth")
    assert "sexp" in direct_claims
