"""Local SQL Server only. Use the current Windows identity and shared memory."""
from contextlib import closing, contextmanager
import hashlib
import os
from pathlib import Path
import re

DATABASE = "ZeroToOneResearch"
MIGRATIONS = Path(__file__).parent / "sql" / "migrations"


def connection_string():
    host = os.environ.get("THIEL_SQL_SERVER", os.environ.get("COMPUTERNAME", ""))
    if not host or not re.fullmatch(r"[A-Za-z0-9_-]+", host):
        raise ValueError("Expected a local default SQL Server instance")
    if host.casefold() != os.environ.get("COMPUTERNAME", "").casefold():
        raise ValueError("Only this machine is supported")
    # Certificate trust is confined to local shared memory. Never fall back to TCP.
    return (f"DRIVER={{ODBC Driver 17 for SQL Server}};SERVER=lpc:{host};"
            f"DATABASE={DATABASE};Trusted_Connection=yes;Encrypt=yes;"
            "TrustServerCertificate=yes;APP=ZeroToOneResearch")


@contextmanager
def connect():
    import pyodbc

    with closing(pyodbc.connect(connection_string(), timeout=5, autocommit=True)) as db:
        db.timeout = 30
        catalog, transport, auth = db.execute(
            "SELECT DB_NAME(), CONNECTIONPROPERTY('net_transport'), "
            "CONNECTIONPROPERTY('auth_scheme')"
        ).fetchone()
        if catalog != DATABASE or transport != "Shared memory" or auth not in ("NTLM", "KERBEROS"):
            raise RuntimeError("Unexpected catalog, transport or authentication")
        yield db


def approved_snapshot(db):
    snapshot = db.execute("SELECT snapshot_id FROM research.active_snapshot").fetchval()
    if snapshot is None:
        raise LookupError("No approved snapshot. Pin a sealed ID for validation.")
    return snapshot


def scripts():
    result = []
    for version, path in enumerate(sorted(MIGRATIONS.glob("*.sql")), 1):
        if not path.name.startswith(f"{version:04d}_"):
            raise ValueError(f"Missing or duplicate migration before {path.name}")
        sql = path.read_text(encoding="utf-8-sig")
        digest = hashlib.sha256(sql.encode()).hexdigest()
        result.append((version, path.name, digest, sql))
    if not result:
        raise ValueError("No migration files")
    return result


def pending(history, migrations):
    applied = [tuple(row) for row in history]
    if applied != [m[:3] for m in migrations[:len(applied)]]:
        raise RuntimeError("Migration history differs from local files")
    return migrations[len(applied):]


def migrate():
    migrations = scripts()
    with connect() as db:
        db.execute("SET XACT_ABORT ON; SET NOCOUNT ON; BEGIN TRANSACTION")
        try:
            db.execute("""
                DECLARE @rc int
                EXEC @rc = sys.sp_getapplock @Resource='research_migration',
                    @LockMode='Exclusive', @LockOwner='Transaction', @LockTimeout=5000
                IF @rc < 0 THROW 51001, 'Migration lock unavailable', 1;
            """)
            history = []
            if db.execute("SELECT OBJECT_ID('dbo.schema_migrations','U')").fetchval() is not None:
                history = db.execute(
                    "SELECT version, filename, checksum_sha256 FROM dbo.schema_migrations ORDER BY version"
                ).fetchall()
            todo = pending(history, migrations)
            for version, filename, digest, sql in todo:
                db.execute(sql)
                db.execute("INSERT dbo.schema_migrations(version, filename, checksum_sha256) "
                           "VALUES (?, ?, ?)", version, filename, digest)
            db.execute("COMMIT TRANSACTION")
        except Exception:
            db.execute("IF XACT_STATE() <> 0 ROLLBACK TRANSACTION")
            raise
    return [m[1] for m in todo]


def verify():
    with connect() as db:
        history = db.execute(
            "SELECT version, filename, checksum_sha256 FROM dbo.schema_migrations ORDER BY version"
        ).fetchall()
        if pending(history, scripts()):
            raise RuntimeError("Pending migrations")
        roles = db.execute("""
            SELECT COUNT(*) FROM sys.database_principals
            WHERE type='R' AND name IN ('research_loader','research_builder')
        """).fetchval()
        if roles != 2:
            raise RuntimeError("Missing project roles")
        db.execute("CREATE TABLE #probe (id int PRIMARY KEY, label nvarchar(80))")
        db.execute("BEGIN TRANSACTION")
        try:
            db.execute("INSERT #probe VALUES (?, ?)", 1, "stage 2.1")
            if db.execute("SELECT label FROM #probe WHERE id=1").fetchval() != "stage 2.1":
                raise RuntimeError("Read-back failed")
        finally:
            db.execute("ROLLBACK TRANSACTION")
        if db.execute("SELECT COUNT(*) FROM #probe").fetchval():
            raise RuntimeError("Rollback failed")
        return {"catalog": DATABASE, "version": history[-1][0], "roles": roles,
                "insert_read_rollback": "passed", "transport": "Shared memory"}


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["migrate", "verify"])
    args = parser.parse_args()
    print(migrate() if args.action == "migrate" else verify())
