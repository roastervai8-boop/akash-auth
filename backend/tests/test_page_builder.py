"""Main Page Builder tests.

Two jobs:

1. The endpoint is admin-only, returns a signed pack, and audits the action.
2. The protected content NEVER reaches the browser bundle. The marker and a
   set of distinctive prompt phrases must not appear in the frontend sources
   nor in a built `.next/static` bundle. This is the anti-dump guarantee:
   a scraper that copies the site (or an AI that reads the dumped files)
   gets no prompt, no snippet and no credential.
"""

from pathlib import Path

from httpx import AsyncClient
from sqlalchemy import select

from app.db import get_session_factory
from app.models import AuditLog
from app.page_builder import (
    PROTECTED_MARKER,
    body_digest,
    build_pack_message,
    build_prompt,
    build_snippets,
    get_target,
    sign_pack,
)
from app.security import derive_signing_public_key_hex, verify_auth_signature
from tests.conftest import admin_headers

REPO_DIR = Path(__file__).resolve().parents[2]
FRONTEND_DIR = REPO_DIR / "frontend"

# Phrases that only exist in the protected server-side prompt/snippets.
PROTECTED_PHRASES = (
    PROTECTED_MARKER,
    "AKASH AUTH - Main Page Integration (server-authoritative)",
    "Definition of done",
    "Non-negotiable rules",
    "akash_main_gate.cpp",
    "akashMainGate.ts",
    "akash_main_gate.dart",
    "AkashMainGate.kt",
    "ProtectedMainPage.tsx",
    "akash_main_gate.py",
)


async def _seed_app(client: AsyncClient, headers: dict[str, str], name: str = "Builder App") -> str:
    res = await client.post(
        "/api/admin/applications",
        json={"name": name, "version": "1.0.0"},
        headers=headers,
    )
    assert res.status_code == 201, res.text
    return res.json()["app_id"]


# ---------------------------------------------------------------------------
# Endpoint behaviour
# ---------------------------------------------------------------------------


async def test_page_builder_requires_admin_session(client: AsyncClient) -> None:
    res = await client.post(
        "/api/admin/page-builder",
        json={"app_id": "app_whatever", "target": "cpp", "mode": "both"},
    )
    assert res.status_code == 401


async def test_targets_endpoint_requires_admin_session(client: AsyncClient) -> None:
    assert (await client.get("/api/admin/page-builder/targets")).status_code == 401


async def test_targets_endpoint_lists_targets(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    res = await client.get("/api/admin/page-builder/targets", headers=headers)
    assert res.status_code == 200
    ids = {item["id"] for item in res.json()}
    assert {"cpp", "csharp", "python", "android", "flutter", "web"} <= ids


async def test_page_builder_returns_signed_prompt(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await _seed_app(client, headers)

    res = await client.post(
        "/api/admin/page-builder",
        json={
            "app_id": app_id,
            "target": "cpp",
            "mode": "prompt",
            "feature": "Build a premium tab lock",
        },
        headers=headers,
    )
    assert res.status_code == 200, res.text
    data = res.json()

    assert data["prompt"]
    assert "Build a premium tab lock" in data["prompt"]
    assert app_id in data["prompt"]
    assert data["snippets"] == []
    assert data["server_time"] > 0
    assert len(data["nonce"]) == 24

    # The signature must verify against the app's Ed25519 public key.
    message = build_pack_message(
        app_id=app_id,
        target="cpp",
        mode="prompt",
        server_time=data["server_time"],
        nonce=data["nonce"],
        digest=body_digest(data["prompt"]),
    )
    pub = derive_signing_public_key_hex(app_id)
    assert data["signing_public_key"] == pub
    assert verify_auth_signature(pub, message, data["signature"])


async def test_page_builder_returns_manual_snippets(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await _seed_app(client, headers)

    res = await client.post(
        "/api/admin/page-builder",
        json={"app_id": app_id, "target": "python", "mode": "manual"},
        headers=headers,
    )
    assert res.status_code == 200, res.text
    data = res.json()

    assert data["prompt"] is None
    assert len(data["snippets"]) >= 2
    assert all(snippet["content"] for snippet in data["snippets"])
    assert all(snippet["filename"] for snippet in data["snippets"])


async def test_page_builder_rejects_unknown_target(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await _seed_app(client, headers)

    res = await client.post(
        "/api/admin/page-builder",
        json={"app_id": app_id, "target": "brainfuck", "mode": "both"},
        headers=headers,
    )
    assert res.status_code == 400


async def test_page_builder_rejects_unknown_application(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    res = await client.post(
        "/api/admin/page-builder",
        json={"app_id": "app_does_not_exist", "target": "cpp", "mode": "both"},
        headers=headers,
    )
    assert res.status_code == 404


async def test_page_builder_generation_is_audited(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await _seed_app(client, headers)

    await client.post(
        "/api/admin/page-builder",
        json={"app_id": app_id, "target": "web", "mode": "both"},
        headers=headers,
    )
    async with get_session_factory()() as db:
        rows = (await db.execute(select(AuditLog))).scalars().all()
    hits = [r for r in rows if r.action == "admin.page_builder_generated"]
    assert hits
    assert hits[0].target_id == app_id
    assert hits[0].details["target"] == "web"


async def test_page_builder_never_leaks_app_secret(client: AsyncClient) -> None:
    """The prompt is meant to be pasted into a third-party AI: no secret."""
    headers = await admin_headers(client)
    app_id = await _seed_app(client, headers)

    creds = (await client.get(
        f"/api/admin/applications/{app_id}/credentials", headers=headers
    )).json()
    secret = creds["app_secret"]

    res = await client.post(
        "/api/admin/page-builder",
        json={"app_id": app_id, "target": "cpp", "mode": "both"},
        headers=headers,
    )
    assert res.status_code == 200
    body = res.text
    assert secret not in body


# ---------------------------------------------------------------------------
# Anti-dump guard: the protected content must never be in the browser bundle
# ---------------------------------------------------------------------------


def _frontend_text_files() -> list[Path]:
    files: list[Path] = []
    src = FRONTEND_DIR / "src"
    if src.exists():
        files.extend(p for p in src.rglob("*") if p.is_file() and p.suffix in {".ts", ".tsx", ".js", ".jsx", ".mjs", ".css"})
    static = FRONTEND_DIR / ".next" / "static"
    if static.exists():
        files.extend(p for p in static.rglob("*") if p.is_file() and p.suffix in {".js", ".css", ".map", ".html", ".txt"})
    return files


def test_protected_content_is_absent_from_frontend_sources() -> None:
    """The prompt/snippet text must not exist anywhere in the frontend code."""
    files = _frontend_text_files()
    assert files, "frontend sources not found — guard would be vacuous"

    offenders: list[str] = []
    for path in files:
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for phrase in PROTECTED_PHRASES:
            if phrase in text:
                offenders.append(f"{path.relative_to(REPO_DIR)} contains {phrase!r}")
    assert not offenders, "protected builder content leaked into the frontend:\n" + "\n".join(offenders)


def test_protected_content_is_absent_from_frontend_sources_even_if_built() -> None:
    """Same guard, but explicitly covering the built bundle when present."""
    static = FRONTEND_DIR / ".next" / "static"
    if not static.exists():
        return
    for path in static.rglob("*"):
        if not path.is_file() or path.suffix not in {".js", ".css", ".map", ".html", ".txt"}:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for phrase in PROTECTED_PHRASES:
            assert phrase not in text, f"{path} contains protected phrase {phrase!r}"


def test_builder_content_is_server_side_only() -> None:
    """The builder module lives on the server and exposes the protected text."""
    assert get_target("cpp") is not None
    snippets = build_snippets(
        "cpp",
        api_url="https://api.example.test",
        app_id="app_test",
        version="1.0.0",
        pub_key="ab" * 32,
    )
    assert snippets
    prompt = build_prompt(
        "cpp",
        api_url="https://api.example.test",
        app_id="app_test",
        app_name="Test",
        version="1.0.0",
        pub_key="ab" * 32,
    )
    assert PROTECTED_MARKER in prompt
    # Signature is deterministic for the same inputs.
    sig = sign_pack(
        app_id="app_test",
        target="cpp",
        mode="prompt",
        server_time=1000,
        nonce="n" * 24,
        body="hello",
    )
    assert len(sig) == 128
