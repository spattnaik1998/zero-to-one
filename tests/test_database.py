"""Offline checks plus opt-in Windows SQL Server acceptance tests."""
import os

import pytest

from research_data import database as db


def test_integrated_local_only(monkeypatch):
    monkeypatch.setenv("COMPUTERNAME", "test-host")
    monkeypatch.delenv("THIEL_SQL_SERVER", raising=False)
    connection = db.connection_string()
    assert "SERVER=lpc:test-host;" in connection
    assert "Trusted_Connection=yes;Encrypt=yes" in connection
    assert "PWD=" not in connection and "UID=" not in connection
    for invalid in ["remote", "test-host;DATABASE=master", ""]:
        monkeypatch.setenv("THIEL_SQL_SERVER", invalid)
        with pytest.raises(ValueError):
            db.connection_string()


def test_migration_history():
    scripts = db.scripts()
    assert db.pending([], scripts) == scripts
    assert db.pending([s[:3] for s in scripts], scripts) == []
    with pytest.raises(RuntimeError):
        db.pending([(1, scripts[0][1], "wrong")], scripts)
    with pytest.raises(RuntimeError):
        db.pending([(99, "unrecognized", "")], scripts)


def test_migration_gap(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "MIGRATIONS", tmp_path)
    (tmp_path / "0002_gap.sql").write_text("SELECT 1")
    with pytest.raises(ValueError):
        db.scripts()


local = pytest.mark.skipif(os.getenv("THIEL_SQL_TESTS") != "1", reason="requires local SQL Server")


@local
def test_rollback_and_history():
    assert db.verify()["insert_read_rollback"] == "passed"


@local
@pytest.mark.parametrize("role", ["research_builder", "research_loader"])
def test_permissions(role):
    # A loginless user and membership exist only inside the rolled-back transaction.
    with db.connect() as conn:
        conn.execute("BEGIN TRANSACTION")
        try:
            conn.execute("CREATE USER [stage21_probe] WITHOUT LOGIN")
            conn.execute(f"ALTER ROLE [{role}] ADD MEMBER [stage21_probe]")
            conn.execute("EXECUTE AS USER = 'stage21_probe'")
            try:
                assert conn.execute("SELECT COUNT(*) FROM dbo.schema_migrations").fetchval() >= 1
                for permission in ("INSERT", "UPDATE", "DELETE", "ALTER", "CONTROL"):
                    assert conn.execute(
                        "SELECT HAS_PERMS_BY_NAME('dbo.schema_migrations','OBJECT',?)",
                        permission
                    ).fetchval() == 0
                assert conn.execute("SELECT IS_MEMBER('db_owner')").fetchval() == 0
                for obj, permission, allowed_role in (
                    ("research.data_health", "SELECT", "research_builder"),
                    ("research.sec_frame", "SELECT", "research_builder"),
                    ("ingest.publish_run", "EXECUTE", "research_loader"),
                    ("ingest.stage_batch", "EXECUTE", "research_loader"),
                    ("ingest.asset", "UPDATE", None),
                    ("ingest.selection", "DELETE", None),
                    ("ingest.snapshot", "INSERT", None),
                ):
                    # SQL Server can hide object metadata from the unprivileged principal.
                    allowed = conn.execute(
                        "SELECT COALESCE(HAS_PERMS_BY_NAME(?, 'OBJECT', ?), 0)", obj, permission
                    ).fetchval()
                    assert allowed == int(role == allowed_role), (role, obj, permission)
            finally:
                conn.execute("REVERT")
        finally:
            conn.execute("ROLLBACK TRANSACTION")
        assert conn.execute("SELECT USER_ID('stage21_probe')").fetchval() is None
