"""Global loader link — one link every application starts through.

The owner uploads ONE EXE (a release download link) and every integration —
present and future — must go gate -> loader -> real EXE. These tests cover the
storage (one global row), the admin endpoints, the public endpoint the launcher
reads, the auto-attach on upload, the SDK/manifest exposure and the generated
integration snippets.
"""

from httpx import AsyncClient

from app.page_builder import build_snippets
from tests.conftest import admin_headers
from tests.test_api import create_app, create_key

OWNER_LINK = (
    "https://akash-auth-api.onrender.com/api/sdk/updates/"
    "36c95a08-2d1c-4c0c-a91e-037098859751/download"
)


async def _upload(
    client: AsyncClient,
    headers: dict[str, str],
    app_id: str,
    file_name: str = "Umbral.exe",
    content: bytes = b"MZ-fake-exe-bytes",
    version: str = "1.0.0",
):
    return await client.post(
        f"/api/admin/applications/{app_id}/releases",
        headers=headers,
        files={"file": (file_name, content, "application/octet-stream")},
        data={"version": version, "notes": "loader", "bump_app_version": "false"},
    )


async def _login(client: AsyncClient, app_id: str, key_string: str):
    return await client.post(
        "/api/sdk/auth/login",
        json={
            "app_id": app_id,
            "key_string": key_string,
            "username": "buyer1",
            "device_id": "loader-pc-1",
            "platform": "windows",
            "app_version": "1.0.0",
            "client_nonce": "loader-nonce-1",
        },
    )


async def test_loader_link_is_unset_before_any_upload(client: AsyncClient) -> None:
    headers = await admin_headers(client)

    admin_res = await client.get("/api/admin/updates/loader-link", headers=headers)
    assert admin_res.status_code == 200
    body = admin_res.json()
    assert body["link"] is None
    assert body["release_id"] is None

    public = await client.get("/api/sdk/updates/loader")
    assert public.status_code == 404
    assert public.json()["detail"] == "LOADER_LINK_MISSING"


async def test_loader_link_requires_admin(client: AsyncClient) -> None:
    res = await client.get("/api/admin/updates/loader-link")
    assert res.status_code == 401

    put = await client.put(
        "/api/admin/updates/loader-link", json={"link": OWNER_LINK}
    )
    assert put.status_code == 401


async def test_admin_can_set_and_clear_the_global_loader_link(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Loader App")
    up = await _upload(client, headers, app_id)
    assert up.status_code == 201

    set_res = await client.put(
        "/api/admin/updates/loader-link", headers=headers, json={"link": OWNER_LINK}
    )
    assert set_res.status_code == 200, set_res.text
    body = set_res.json()
    assert body["link"] == OWNER_LINK
    assert body["release_id"] == "36c95a08-2d1c-4c0c-a91e-037098859751"
    # the owner link is only a link (its release does not exist in this test db)
    assert body["file_name"] == "AkashLoader.exe"
    assert body["api_url"].endswith("/api/sdk/updates")
    assert body["app_count"] >= 1

    # Clearing removes it again.
    clear = await client.put(
        "/api/admin/updates/loader-link", headers=headers, json={"link": None}
    )
    assert clear.status_code == 200
    assert clear.json()["link"] is None

    public = await client.get("/api/sdk/updates/loader")
    assert public.status_code == 404


async def test_loader_link_rejects_bad_shapes(client: AsyncClient) -> None:
    headers = await admin_headers(client)

    for bad in (
        "ftp://example.com/api/sdk/updates/36c95a08-2d1c-4c0c-a91e-037098859751/download",
        "https://example.com/not-a-release-link.exe",
        "https://example.com/api/sdk/updates/not-a-uuid/download",
    ):
        res = await client.put(
            "/api/admin/updates/loader-link", headers=headers, json={"link": bad}
        )
        assert res.status_code == 422, (bad, res.text)


async def test_upload_auto_attaches_the_link_to_every_application(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    first_app = await create_app(client, headers, "First App")
    second_app = await create_app(client, headers, "Future App")

    up = await _upload(client, headers, first_app)
    assert up.status_code == 201
    link = up.json()["download_url"]

    # Uploading the file made its link the global loader link.
    state = (await client.get("/api/admin/updates/loader-link", headers=headers)).json()
    assert state["link"] == link
    assert state["release_id"] == up.json()["id"]
    assert state["file_name"] == "Umbral.exe"
    assert state["is_published"] is True
    assert state["sha256"] == up.json()["sha256"]

    # A second application (created after the upload) sees the same link.
    public = await client.get("/api/sdk/updates/loader")
    assert public.status_code == 200, public.text
    assert public.json()["link"] == link

    manifest = await client.get("/api/sdk/updates/manifest", params={"app_id": second_app})
    assert manifest.status_code == 200
    loader = manifest.json()["loader"]
    assert loader["link"] == link
    assert loader["file_name"] == "Umbral.exe"
    assert loader["api_url"].endswith("/api/sdk/updates")
    assert loader["check_interval_min"] == 10


async def test_verify_and_login_carry_the_loader_link(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Verify Loader App")
    up = await _upload(client, headers, app_id)
    assert up.status_code == 201
    link = up.json()["download_url"]

    verify = await client.post("/api/sdk/apps/verify", json={"app_id": app_id})
    assert verify.status_code == 200
    assert verify.json()["valid"] is True
    assert verify.json()["loader_link"] == link

    key = await create_key(client, headers, app_id)
    login = await _login(client, app_id, key["key_string"])
    assert login.status_code == 200, login.text
    assert login.json()["session_token"]
    assert login.json()["loader_link"] == link


async def test_unpublishing_the_loader_release_hides_it(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Hide Loader App")
    up = await _upload(client, headers, app_id)
    release_id = up.json()["id"]

    patched = await client.patch(
        f"/api/admin/releases/{release_id}",
        headers=headers,
        params={"is_published": "false"},
    )
    assert patched.status_code == 200, patched.text

    public = await client.get("/api/sdk/updates/loader")
    assert public.status_code == 404

    # the admin still sees what was set, flagged as unpublished
    state = (await client.get("/api/admin/updates/loader-link", headers=headers)).json()
    assert state["link"] == up.json()["download_url"]
    assert state["is_published"] is False


async def test_page_builder_bakes_the_loader_link_into_every_integration(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app_id = await create_app(client, headers, "Builder Loader App")
    up = await _upload(client, headers, app_id)
    assert up.status_code == 201
    link = up.json()["download_url"]

    for target in ("cpp", "csharp", "python", "android", "flutter", "web"):
        res = await client.post(
            "/api/admin/page-builder",
            headers=headers,
            json={"app_id": app_id, "target": target, "mode": "both"},
        )
        assert res.status_code == 200, (target, res.text)
        body = res.json()
        pack = (body.get("prompt") or "") + "\n".join(s["content"] for s in body["snippets"])
        assert link in pack, f"{target} pack does not carry the loader link"


def _snippets(target: str, link: str) -> dict[str, str]:
    items = build_snippets(
        target,
        api_url="https://api.example.test",
        app_id="app_test",
        version="1.0.0",
        pub_key="ab" * 32,
        loader_link=link,
    )
    return {item["filename"]: item["content"] for item in items}


def test_csharp_gate_and_launcher_use_the_loader() -> None:
    files = _snippets("csharp", OWNER_LINK)
    gate = files["AkashMainGate.cs"]
    assert f'public const string LoaderLink = "{OWNER_LINK}";' in gate
    assert "AkashLoader.StartAsync(" in gate
    assert "payloadResource: LoaderPayloadResource" in gate
    assert "using Akash.Auth;" in gate

    launcher = files["AkashLauncher.cs"]
    assert "public static class AkashLoader" in launcher
    assert "public static async Task<StartResult> StartAsync(" in launcher
    assert "string? payloadResource = null" in launcher
    assert "public static async Task<int> ExecLoaderAsync(string[] args)" in launcher
    assert "AKASH_LOADER" in launcher


def test_python_gate_and_launcher_use_the_loader() -> None:
    files = _snippets("python", OWNER_LINK)
    gate = files["akash_main_gate.py"]
    assert f'LOADER_LINK = "{OWNER_LINK}"' in gate
    assert "def start_loader() -> dict:" in gate
    assert "started = start_loader()" in gate
    # the loader is started only after a real server login succeeded
    assert gate.index("def unlock_main_page") < gate.index("started = start_loader()")


def test_cpp_gate_uses_the_loader() -> None:
    files = _snippets("cpp", OWNER_LINK)
    gate = files["akash_main_gate.h"]
    assert OWNER_LINK in gate
    assert "loader" in gate.lower()


def test_android_gate_uses_the_loader() -> None:
    files = _snippets("android", OWNER_LINK)
    gate = files["AkashMainGate.kt"]
    assert f'const val LOADER_LINK = "{OWNER_LINK}"' in gate
    assert "class AkashLoaderActivity" in gate
    assert "AkashLoaderActivity::class.java" in gate
    assert "+ \"/meta\"" in gate
    assert "LOADER_API_URL + \"/loader\"" in gate


def test_flutter_gate_uses_the_loader() -> None:
    files = _snippets("flutter", OWNER_LINK)
    gate = files["akash_main_gate.dart"]
    assert f"static const String loaderLink = '{OWNER_LINK}';" in gate
    assert "Future<String> startAkashLoader(" in gate
    assert "sha256Hex" in gate


def test_web_gate_uses_the_loader() -> None:
    files = _snippets("web", OWNER_LINK)
    gate = files["akashMainGate.ts"]
    assert f'export const AKASH_LOADER_LINK = "{OWNER_LINK}";' in gate
    assert "export async function startLoader(" in gate
    assert "SHA-256 mismatch" in gate


def test_csharp_launcher_arguments_are_escaped() -> None:
    """The generated C# must contain a compilable, escaped string literal."""
    launcher = _snippets("csharp", OWNER_LINK)["AkashLauncher.cs"]
    assert 'var args = "--link \\"" + link + "\\" --dir \\"" + FilesDirectory + "\\" --interval "' in launcher
    # no raw unescaped quote run that would break the generated literal
    assert '"--link ""' not in launcher


def test_loader_works_without_a_baked_link() -> None:
    """An app generated before the link existed still gets it at runtime."""
    files = _snippets("csharp", "")
    gate = files["AkashMainGate.cs"]
    assert 'public const string LoaderLink = "";' in gate
    assert "loaderApiUrl" in gate
    launcher = files["AkashLauncher.cs"]
    assert "FetchLinkFromServerAsync" in launcher
    assert "/loader" in launcher
