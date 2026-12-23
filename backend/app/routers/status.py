"""Live deploy status for the panel's Deploy Status tab.

The baked `deploy-status.json` snapshot is written before the push and before
Render rolls the image, so GitHub and Render always advertise the previous
version. This endpoint answers from the running process instead:

- ``render``  : the build marker of this process, plus the commit date of the
                revision Render deployed (``RENDER_GIT_COMMIT``), falling back to
                container start when the commit is unknown.
- ``github``  : the live HEAD commit of the branch, version parsed from its
                message (``auto: vX.Y.Z``), falling back to this build's marker.
- ``netlify`` : reported by the panel itself - the bundle the browser is running
                *is* the published build, and there is no token-free way for the
                API to read Netlify's publish time.
- ``migrations``: the alembic revision stamped in the database against the head
                this build ships with, so a silently failed migration is visible
                in the panel instead of turning the kill-switch into a 500.

GitHub is read unauthenticated (public repo), the payload carries versions and
timestamps only, and a probe failure degrades to the fallback instead of
returning an error.
"""

import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
from fastapi import APIRouter
from sqlalchemy import text

from app.config import settings
from app.schemas import DeployStatusResponse, MigrationStatus, ServiceLiveStatus
from app.version import API_VERSION

router = APIRouter(tags=["status"])

# Import time of this module == the moment this build started serving.
BOOT_AT = datetime.now(timezone.utc)

BACKEND_DIR = Path(__file__).resolve().parents[2]

_VERSION_IN_MESSAGE = re.compile(r"v?(\d+\.\d+\.\d+)")
_GITHUB_HEADERS = {
    "User-Agent": "akash-auth-deploy-status",
    "Accept": "application/vnd.github+json",
}

# { "at": epoch, "github": ServiceLiveStatus, "render": ServiceLiveStatus }
_cache: dict[str, object] = {"at": 0.0, "github": None, "render": None}


def _commit_datetime(commit: dict) -> str | None:
    """Committer date, falling back to author date.

    GitHub nests the real payload under "commit" on list responses and returns
    it flat on some single-commit shapes, so both are accepted.
    """
    inner = commit.get("commit") if isinstance(commit.get("commit"), dict) else {}
    for source in (inner, commit):
        for key in ("committer", "author"):
            value = (source.get(key) or {}).get("date")
            if isinstance(value, str) and value:
                return value
    return None


def _commit_message(commit: dict) -> str | None:
    """Full commit message, nested or flat."""
    inner = commit.get("commit") if isinstance(commit.get("commit"), dict) else {}
    for source in (inner, commit):
        value = source.get("message")
        if isinstance(value, str) and value:
            return value
    return None


def _version_from(message: str | None) -> str | None:
    if not message:
        return None
    match = _VERSION_IN_MESSAGE.search(message)
    return match.group(1) if match else None


async def _github_json(path: str) -> dict | list | None:
    """GET one GitHub REST path. Any failure returns None - never raises."""
    if not settings.github_repo:
        return None
    url = f"https://api.github.com/repos/{settings.github_repo.strip('/')}{path}"
    try:
        async with httpx.AsyncClient(timeout=settings.status_probe_timeout) as http:
            response = await http.get(url, headers=_GITHUB_HEADERS)
        if response.status_code != 200:
            return None
        data = response.json()
    except Exception:  # noqa: BLE001 - status must degrade, the panel stays up
        return None
    return data if isinstance(data, (dict, list)) else None


def _head_commit(data: dict | list | None) -> dict | None:
    if isinstance(data, list) and data and isinstance(data[0], dict):
        return data[0]
    if isinstance(data, dict) and data.get("sha"):
        return data
    return None


async def _probe() -> tuple[ServiceLiveStatus, ServiceLiveStatus]:
    """Read the live HEAD commit and the revision this process was built from."""
    deployed_sha = (
        os.environ.get("RENDER_GIT_COMMIT")
        or os.environ.get("DEPLOY_GIT_COMMIT")
        or ""
    ).strip()
    deployed_short = deployed_sha[:7] or None

    head = _head_commit(
        await _github_json(f"/commits?sha={settings.github_branch}&per_page=1")
    )
    head_sha = (head or {}).get("sha", "")
    head_message = _commit_message(head) if head else None
    github = ServiceLiveStatus(
        version=_version_from(head_message) or API_VERSION,
        deployed_at=_commit_datetime(head) if head else None,
        sha=head_sha[:7] or None,
        message=(head_message or "").splitlines()[0] if head_message else None,
        online=head is not None,
        source="live" if head else "build",
    )

    # The deploy timestamp Render does not give us: ask GitHub when the commit
    # that produced this container was actually committed.
    deployed_date: str | None = None
    deployed_message = head_message
    if head and deployed_sha and head_sha.startswith(deployed_sha):
        deployed_date = _commit_datetime(head)
    elif deployed_sha:
        deployed = _head_commit(await _github_json(f"/commits/{deployed_sha}"))
        deployed_date = _commit_datetime(deployed) if deployed else None
        deployed_message = _commit_message(deployed) or deployed_message

    render = ServiceLiveStatus(
        version=API_VERSION,
        deployed_at=deployed_date or BOOT_AT.isoformat(),
        sha=deployed_short,
        message=(deployed_message or "").splitlines()[0] if deployed_message else None,
        online=True,
        source="live" if deployed_date else "boot",
    )
    return github, render


_expected: str | None = None
_expected_done = False


def _expected_revision() -> str | None:
    """Head of the migration chain this build ships with.

    Memoised, failure included: it is a property of the code in this container,
    so it cannot change while the process lives. Walking the alembic script
    directory is a synchronous filesystem scan, and doing it on every panel poll
    steals CPU from the licence calls sharing this single small worker.
    """
    global _expected, _expected_done
    if _expected_done:
        return _expected
    value: str | None = None
    try:
        from alembic.config import Config
        from alembic.script import ScriptDirectory

        cfg = Config(str(BACKEND_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
        cfg.set_main_option("path_separator", os.pathsep)  # silence alembic's legacy-split warning
        heads = ScriptDirectory.from_config(cfg).get_heads()
        value = heads[0] if heads else None
    except Exception:  # noqa: BLE001 - a status read must never fail
        value = None
    _expected = value
    _expected_done = True
    return value


_migrations_cache: tuple[float, MigrationStatus | None] = (0.0, None)


async def _migrations() -> MigrationStatus:
    """Compare the stamped alembic revision with the one this build expects.

    ``start.sh`` runs migrations on boot; when one fails the container still
    serves traffic with the old schema, which is exactly how a kill-switch rule
    (e.g. the ``paused`` key status) can silently stop working in production.

    Cached like the rest of the payload: the schema only moves on a deploy, and
    an unprobed read must not occupy a pooled connection every time the panel
    refreshes.
    """
    global _migrations_cache
    now = time.time()
    stamp, cached = _migrations_cache
    if cached is not None and now - stamp < max(1, settings.status_cache_seconds):
        return cached

    applied: str | None = None
    try:
        from app.db import get_session_factory

        async with get_session_factory()() as db:
            applied = (await db.execute(
                text("select version_num from alembic_version limit 1")
            )).scalar_one_or_none()
    except Exception:  # noqa: BLE001 - no alembic_version table on create_all DBs
        applied = None
    expected = _expected_revision()
    result = MigrationStatus(
        applied=applied,
        expected=expected,
        up_to_date=bool(applied and expected and applied == expected),
    )
    _migrations_cache = (now, result)
    return result


@router.get("/status", response_model=DeployStatusResponse)
async def deploy_status() -> DeployStatusResponse:
    """Per-service version + deploy time, measured live by the running API."""
    now = time.time()
    stale = now - float(_cache["at"]) >= max(1, settings.status_cache_seconds)
    if stale or _cache["github"] is None or _cache["render"] is None:
        try:
            _cache["github"], _cache["render"] = await _probe()
            _cache["at"] = now
        except Exception:  # noqa: BLE001 - never fail a status read
            _cache["github"] = _cache["github"] or ServiceLiveStatus(source="build")
            _cache["render"] = _cache["render"] or ServiceLiveStatus(
                version=API_VERSION, deployed_at=BOOT_AT.isoformat(), source="boot"
            )

    netlify = ServiceLiveStatus(source="panel")
    return DeployStatusResponse(
        version=API_VERSION,
        generated_at=datetime.now(timezone.utc).isoformat(),
        github=_cache["github"],  # type: ignore[arg-type]
        netlify=netlify,
        render=_cache["render"],  # type: ignore[arg-type]
        migrations=await _migrations(),
    )
