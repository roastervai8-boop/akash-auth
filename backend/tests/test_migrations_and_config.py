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
