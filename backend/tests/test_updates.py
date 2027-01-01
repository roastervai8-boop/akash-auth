"""Online file auto-update: upload -> manifest -> check -> download."""

import hashlib
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select

from app.db import get_session_factory
from app.models import ReleaseBlobChunk
from app.routers.updates import _BLOB_CHUNK_BYTES
from tests.conftest import admin_headers


async def _create_app(client: AsyncClient, headers: dict[str, str], name: str = "UpdaterApp") -> dict:
    res = await client.post("/api/admin/applications", headers=headers, json={"name": name})
    assert res.status_code == 201, res.text
    return res.json()


async def _upload(
    client: AsyncClient,
    headers: dict[str, str],
    app_id: str,
    file_name: str = "Loader.exe",
    content: bytes = b"MZ-fake-exe-bytes",
    version: str = "1.0.1",
    notes: str = "first build",
    bump: bool = False,
):
    return await client.post(
        f"/api/admin/applications/{app_id}/releases",
        headers=headers,
        files={"file": (file_name, content, "application/octet-stream")},
        data={
            "version": version,
            "notes": notes,
            "bump_app_version": "true" if bump else "false",
        },
    )


async def test_upload_list_manifest_download_roundtrip(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app = await _create_app(client, headers)
    payload = b"MZ\x90\x00 loader v1 bytes" * 10
    sha = hashlib.sha256(payload).hexdigest()

    up = await _upload(client, headers, app["app_id"], content=payload)
    assert up.status_code == 201, up.text
    release = up.json()
    assert release["file_name"] == "Loader.exe"
    assert release["sha256"] == sha
    assert release["size_bytes"] == len(payload)
    assert release["is_published"] is True
    assert release["download_url"].endswith(f"/api/sdk/updates/{release['id']}/download")

    # Admin list shows it
    listed = await client.get(f"/api/admin/applications/{app['app_id']}/releases", headers=headers)
    assert listed.status_code == 200
    assert [r["id"] for r in listed.json()] == [release["id"]]

    # Public manifest (what a loader reads)
    manifest = await client.get("/api/sdk/updates/manifest", params={"app_id": app["app_id"]})
    assert manifest.status_code == 200, manifest.text
    body = manifest.json()
    assert body["app_id"] == app["app_id"]
    assert body["public_key"]
    files = body["files"]
    assert len(files) == 1
    assert files[0]["file_name"] == "Loader.exe"
    assert files[0]["sha256"] == sha
    assert files[0]["download_url"].endswith(f"/api/sdk/updates/{release['id']}/download")

    # Download returns the exact bytes
    dl = await client.get(f"/api/sdk/updates/{release['id']}/download")
    assert dl.status_code == 200
    assert dl.content == payload
    assert dl.headers["x-update-sha256"] == sha
    assert "Loader.exe" in dl.headers["content-disposition"]

    after = await client.get(f"/api/admin/applications/{app['app_id']}/releases", headers=headers)
    assert after.json()[0]["download_count"] == 1


async def test_check_says_up_to_date_then_detects_new_version(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app = await _create_app(client, headers)
    old = b"old loader"
    new = b"new loader v2 with fixes"
    up1 = await _upload(client, headers, app["app_id"], content=old, version="1.0.1")
    old_sha = hashlib.sha256(old).hexdigest()

    same = await client.post(
        "/api/sdk/updates/check",
        json={
            "app_id": app["app_id"],
            "client_version": "1.0.1",
            "local_files": [{"file_name": "Loader.exe", "sha256": old_sha}],
        },
    )
    assert same.status_code == 200, same.text
    body = same.json()
    assert body["update_required"] is False
    assert body["updates"] == []
    assert body["up_to_date"] == ["Loader.exe"]

    up2 = await _upload(client, headers, app["app_id"], content=new, version="1.0.2")
    assert up2.status_code == 201
    new_sha = hashlib.sha256(new).hexdigest()

    stale = await client.post(
        "/api/sdk/updates/check",
        json={
            "app_id": app["app_id"],
            "client_version": "1.0.1",
            "local_files": [{"file_name": "Loader.exe", "sha256": old_sha}],
        },
    )
    body = stale.json()
    assert body["update_required"] is True
    assert len(body["updates"]) == 1
    assert body["updates"][0]["sha256"] == new_sha
    assert body["updates"][0]["version"] == "1.0.2"
    assert body["updates"][0]["pinned"] is True

    # The manifest only advertises the newest published release per file name
    manifest = await client.get("/api/sdk/updates/manifest", params={"app_id": app["app_id"]})
    assert [f["sha256"] for f in manifest.json()["files"]] == [new_sha]
    assert up1.json()["id"] != up2.json()["id"]


async def test_pin_unpin_publish_and_delete(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app = await _create_app(client, headers)
    up = await _upload(client, headers, app["app_id"], content=b"v1")
    rid = up.json()["id"]
    sha = up.json()["sha256"]

    # Unpinned: a loader that already knows Loader.exe still gets told
    unp = await client.patch(f"/api/admin/releases/{rid}?is_active=false", headers=headers)
    assert unp.status_code == 200
    assert unp.json()["is_active"] is False

    check = await client.post(
        "/api/sdk/updates/check",
        json={
            "app_id": app["app_id"],
            "local_files": [{"file_name": "Loader.exe", "sha256": "0" * 64}],
        },
    )
    assert check.json()["update_required"] is True
    assert check.json()["updates"][0]["pinned"] is False

    # A loader with different files is not dragged into an unpinned release
    other = await client.post(
        "/api/sdk/updates/check",
        json={
            "app_id": app["app_id"],
            "local_files": [{"file_name": "Other.dll", "sha256": "0" * 64}],
        },
    )
    assert other.json()["update_required"] is False

    # Unpublishing hides it from manifest, check and download
    off = await client.patch(f"/api/admin/releases/{rid}?is_published=false", headers=headers)
    assert off.json()["is_published"] is False
    manifest = await client.get("/api/sdk/updates/manifest", params={"app_id": app["app_id"]})
    assert manifest.json()["files"] == []
    dl = await client.get(f"/api/sdk/updates/{rid}/download")
    assert dl.status_code == 404

    # Publish again then delete
    on = await client.patch(f"/api/admin/releases/{rid}?is_published=true", headers=headers)
    assert on.status_code == 200
    deleted = await client.delete(f"/api/admin/releases/{rid}", headers=headers)
    assert deleted.status_code == 200
    gone = await client.get(f"/api/sdk/updates/{rid}/download")
    assert gone.status_code == 404
    assert sha  # used


async def test_upload_validation_and_bump_admin_version(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app = await _create_app(client, headers)

    bad = await _upload(client, headers, app["app_id"], file_name="notes.txt", content=b"x")
    assert bad.status_code == 400

    empty = await _upload(client, headers, app["app_id"], content=b"")
    assert empty.status_code == 400

    unknown = await _upload(client, headers, "app_does_not_exist", content=b"x")
    assert unknown.status_code == 404

    bumped = await _upload(
        client, headers, app["app_id"], content=b"v2", version="9.9.9", bump=True
    )
    assert bumped.status_code == 201, bumped.text
    apps = await client.get("/api/admin/applications", headers=headers)
    current = [a for a in apps.json() if a["app_id"] == app["app_id"]][0]
    assert current["version"] == "9.9.9"


async def test_delete_app_and_admin_manifest_preview(client: AsyncClient) -> None:
    headers = await admin_headers(client)
    app = await _create_app(client, headers)
    up = await _upload(client, headers, app["app_id"], content=b"dll-bytes", file_name="Core.dll")
    assert up.status_code == 201

    preview = await client.get(
        f"/api/admin/applications/{app['app_id']}/update-manifest", headers=headers
    )
    assert preview.status_code == 200
    assert preview.json()["files"][0]["file_name"] == "Core.dll"

    dl = await client.get("/api/admin/applications", headers=headers)
    assert dl.status_code == 200
    removed = await client.delete(f"/api/admin/applications/{app['app_id']}", headers=headers)
    assert removed.status_code == 200
    manifest = await client.get("/api/sdk/updates/manifest", params={"app_id": app["app_id"]})
    assert manifest.status_code == 404


async def test_update_endpoints_require_admin(client: AsyncClient) -> None:
    res = await client.get("/api/admin/applications/x/releases")
    assert res.status_code == 401


async def test_link_meta_for_one_link_updater(client: AsyncClient) -> None:
    """The Copy link URL + /meta tells the loader the file name and hash."""
    headers = await admin_headers(client)
    app = await _create_app(client, headers)
    payload = b"MZ one-link loader bytes"
    sha = hashlib.sha256(payload).hexdigest()
    up = await _upload(client, headers, app["app_id"], content=payload, file_name="Loader.exe")
    assert up.status_code == 201, up.text
    rid = up.json()["id"]

    meta = await client.get(f"/api/sdk/updates/{rid}/download/meta")
    assert meta.status_code == 200, meta.text
    body = meta.json()
    assert body["file_name"] == "Loader.exe"
    assert body["sha256"] == sha
    assert body["size_bytes"] == len(payload)
    assert body["download_url"].endswith(f"/api/sdk/updates/{rid}/download")

    # A link that points at a hidden release is not usable
    await client.patch(f"/api/admin/releases/{rid}?is_published=false", headers=headers)
    hidden = await client.get(f"/api/sdk/updates/{rid}/download/meta")
    assert hidden.status_code == 404

    # The plain link still downloads the exact bytes and counts the hit
    await client.patch(f"/api/admin/releases/{rid}?is_published=true", headers=headers)
    dl = await client.get(f"/api/sdk/updates/{rid}/download")
    assert dl.status_code == 200
    assert dl.content == payload
    after = await client.get(f"/api/admin/applications/{app['app_id']}/releases", headers=headers)
    assert after.json()[0]["download_count"] == 1


async def test_big_file_is_stored_in_pieces_and_comes_back_whole(client: AsyncClient) -> None:
    """A file bigger than one piece must survive the round trip.

    The bytes go into the database in pieces (one statement per piece), so a
    big upload does not run into the statement timeout any more. The download
    has to put the pieces back together in the right order.
    """
    headers = await admin_headers(client)
    app = await _create_app(client, headers)
    # One full piece plus a small tail.
    payload = bytes(range(256)) * ((_BLOB_CHUNK_BYTES // 256) + 40)
    assert len(payload) > _BLOB_CHUNK_BYTES
    sha = hashlib.sha256(payload).hexdigest()

    up = await _upload(client, headers, app["app_id"], file_name="Big.exe", content=payload)
    assert up.status_code == 201, up.text
    release = up.json()
    assert release["sha256"] == sha
    assert release["size_bytes"] == len(payload)

    # The bytes really are spread over more than one row.
    async with get_session_factory()() as db:
        count = await db.scalar(
            select(func.count())
            .select_from(ReleaseBlobChunk)
            .where(ReleaseBlobChunk.release_id == UUID(release["id"]))
        )
    assert count == 2

    dl = await client.get(f"/api/sdk/updates/{release['id']}/download")
    assert dl.status_code == 200
    assert dl.content == payload
    assert dl.headers["x-update-sha256"] == sha
