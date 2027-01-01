"""Deployment-safety tests.

Two production killers are guarded here:

1. Alembic revision ids must fit ``alembic_version.version_num`` (VARCHAR(32)
   on PostgreSQL). A longer id makes ``alembic upgrade head`` fail inside
   start.sh, the container crash-loops, and Railway silently rolls back to
   the previous build — the site keeps serving the old code with no visible
   error.
2. The panel lockdown list must accept the comma-separated spelling used in
   the Railway dashboard, not only a JSON array.
"""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

from app.config import Settings
from app.db import KEY_STATUS_LABELS, KEY_STATUS_TYPE, ensure_key_status_labels

BACKEND_DIR = Path(__file__).resolve().parents[1]
VERSIONS_DIR = BACKEND_DIR / "alembic" / "versions"

# alembic_version.version_num is VARCHAR(32) in PostgreSQL.
MAX_REVISION_ID_LENGTH = 32


def _script_directory() -> ScriptDirectory:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    return ScriptDirectory.from_config(cfg)


def test_revision_ids_fit_the_version_table() -> None:
    """Every revision id must be <= 32 chars or the deploy crashes."""
    script = _script_directory()
    revisions = list(script.walk_revisions())
    assert revisions, "no alembic revisions found"
    for rev in revisions:
        assert len(rev.revision) <= MAX_REVISION_ID_LENGTH, (
            f"revision id {rev.revision!r} is {len(rev.revision)} chars; "
            f"alembic_version.version_num is VARCHAR({MAX_REVISION_ID_LENGTH})"
        )


def test_migration_chain_has_a_single_head() -> None:
    """Two heads make `alembic upgrade head` ambiguous."""
    script = _script_directory()
    assert len(script.get_heads()) == 1, f"multiple heads: {script.get_heads()}"


def test_every_migration_exposes_upgrade_and_downgrade() -> None:
    script = _script_directory()
    for rev in script.walk_revisions():
        module = rev.module
        assert hasattr(module, "upgrade"), f"{rev.revision} has no upgrade()"
        assert hasattr(module, "downgrade"), f"{rev.revision} has no downgrade()"


def test_head_revision_adds_the_key_value_table() -> None:
    """0008 added paused keys; 0009 added the online auto-update tables;
    0010 adds the global key_value store (the one global loader link);
    0011 stores the release files in pieces."""
    script = _script_directory()
    assert script.get_heads() == ["0011_blob_chunks"]
    revisions = {rev.revision for rev in script.walk_revisions()}
    assert "0008_key_paused_status" in revisions
    assert "0009_update_releases" in revisions


def test_paused_status_migration_is_safe_on_postgres() -> None:
    """Render runs this inside a transaction on PostgreSQL.

    ``ALTER TYPE ... ADD VALUE`` inside a transaction block aborts the whole
    upgrade, and ``BEFORE``/``AFTER`` needs PostgreSQL 12+. Both made the
    ``paused`` status a 500 in production while the container kept serving.
    """
    source = (VERSIONS_DIR / "0008_key_paused_status.py").read_text(encoding="utf-8")
    upgrade = source[source.index("def upgrade()"): source.index("def downgrade()")]

    assert "autocommit_block()" in upgrade, "ADD VALUE must run outside the transaction"
    statements = [line for line in upgrade.splitlines() if "ADD VALUE" in line]
    assert any("exec_driver_sql" in line for line in statements), "no ADD VALUE is executed"
    assert all("BEFORE" not in line and "AFTER" not in line for line in statements), "PG 12+ only"
    assert "IF NOT EXISTS" in upgrade
    assert '"paused" in labels' in upgrade, "a retried boot must stay idempotent"


def test_init_db_no_longer_swallows_a_failed_upgrade() -> None:
    """start.sh must not crash-loop, but a skipped migration has to be visible."""
    source = (BACKEND_DIR / "init_db.py").read_text(encoding="utf-8")
    assert "_postgres_tables_without_version()" in source, "create_all Postgres DBs never migrate"
    assert "ALEMBIC UPGRADE FAILED" in source
    assert "ensure_key_status_labels" in source


def test_init_db_runs_every_async_step_on_one_loop() -> None:
    """An asyncpg pool cannot outlive the loop that opened it.

    Each ``asyncio.run`` builds and tears down its own loop, so the enum top-up
    and the Postgres stamp probe failed after ``create_all`` had already cached
    an engine. Render therefore kept reporting ``migrations.applied = null`` and
    pausing a key stayed a 500.
    """
    source = (BACKEND_DIR / "init_db.py").read_text(encoding="utf-8")
    assert source.count("asyncio.run(") == 1, "boot needs a single event loop"
    assert "await _postgres_tables_without_version()" in source, "probe must run inside that loop"
    assert "await get_engine().dispose()" in source, "the pool must be released before the loop ends"


async def test_key_status_topup_runs_on_every_boot(client) -> None:
    """The label guarantee is a no-op on SQLite, and never an error."""
    assert KEY_STATUS_LABELS == ("active", "paused", "inactive", "banned")
    assert KEY_STATUS_TYPE == "key_status"
    assert await ensure_key_status_labels() == "skipped (not postgres)"


def test_admin_ip_allowlist_accepts_csv(monkeypatch) -> None:
    monkeypatch.setenv("ADMIN_IP_ALLOWLIST", "203.0.113.7, 198.51.100.4")
    settings = Settings(_env_file=None)
    assert settings.admin_ip_allowlist == ["203.0.113.7", "198.51.100.4"]


def test_admin_ip_allowlist_accepts_json_array(monkeypatch) -> None:
    monkeypatch.setenv("ADMIN_IP_ALLOWLIST", '["203.0.113.7"]')
    settings = Settings(_env_file=None)
    assert settings.admin_ip_allowlist == ["203.0.113.7"]


def test_admin_ip_allowlist_defaults_to_empty(monkeypatch) -> None:
    monkeypatch.delenv("ADMIN_IP_ALLOWLIST", raising=False)
    settings = Settings(_env_file=None)
    assert settings.admin_ip_allowlist == []


def test_cors_wildcard_origins_become_a_regex() -> None:
    """``https://*.netlify.app`` must match a renamed Netlify site.

    Starlette compares exact strings for allow_origins, so the wildcard entry
    used to be a no-op and every new Netlify panel origin got a CORS 400.
    """
    import re

    from app.main import _cors_patterns

    exact, rx = _cors_patterns(
        [
            "https://akash-auth.netlify.app",
            "https://*.netlify.app",
            "https://akash-auth-panel.onrender.com",
        ]
    )
    assert "https://akash-auth.netlify.app" in exact
    assert rx is not None
    pattern = re.compile(rx)
    assert pattern.match("https://akash-auth-2.netlify.app")
    assert pattern.match("https://some-preview.netlify.app")
    assert not pattern.match("https://evil.com")
    assert not pattern.match("https://x.netlify.app.evil.com")


def test_cors_without_wildcards_has_no_regex() -> None:
    from app.main import _cors_patterns

    exact, rx = _cors_patterns(["https://akash-auth.netlify.app"])
    assert exact == ["https://akash-auth.netlify.app"]
    assert rx is None
