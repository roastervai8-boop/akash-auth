"""Release-marker tests.

The API exposes its live build marker on /api/health and the frontend keeps
its own version file. They must always match, otherwise "is the new build
live?" becomes guesswork and the site can advertise a version the backend
never shipped.
"""

import re
from pathlib import Path

from httpx import AsyncClient

from app.version import API_VERSION

REPO_DIR = Path(__file__).resolve().parents[2]
SITE_VERSION_FILE = REPO_DIR / "frontend" / "src" / "lib" / "site-version.ts"


async def test_health_reports_the_live_build_marker(client: AsyncClient) -> None:
    res = await client.get("/api/health")
    assert res.status_code == 200
    assert res.json()["version"] == API_VERSION


def test_api_and_frontend_versions_match() -> None:
    source = SITE_VERSION_FILE.read_text(encoding="utf-8")
    match = re.search(r'SITE_VERSION\s*=\s*"([^"]+)"', source)
    assert match, "SITE_VERSION not found in site-version.ts"
    assert match.group(1) == API_VERSION, (
        f"frontend site version {match.group(1)} != backend API_VERSION {API_VERSION}"
    )
