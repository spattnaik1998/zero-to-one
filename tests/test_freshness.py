"""Opt-in SSMS freshness checks using a disposable catalog."""
from hashlib import sha256
from pathlib import Path

import pytest

from test_ingestion import catalog
from research_data.importer import Request, Source, LoadError, load
from research_data.economic_import import parser
from research_data.refresh import refresh
from research_data import providers


def freshness_report(db):
    sql = Path(__file__).resolve().parents[1] / "research_data/sql/freshness.sql"
    cursor = db.execute(sql.read_text(encoding="ascii"))
    results = []
    while True:
        if cursor.description:
            results.append(cursor.fetchall())
        if not cursor.nextset():
            break
    summary, policies, detail = results
    assert len(detail) == summary[0].monitored == sum(row.monitored for row in policies)
    return summary[0], {r.logical_name: r for r in detail}


def test_freshness_report(catalog, monkeypatch):
    db = catalog
    payload = b"date,value\n2020-01-01,1\n2020-02-01,.\n"

    def retained(name, data):
        return Source("FRED", name, "series_observation", parser(name, "FRED", sha256(data).hexdigest()),
                      "economic-v1", fetch=lambda: data, retained=True)

    first = load(db, [Request(retained("MONITOR", payload)),
                      Request(retained("EMPTY", b"date,value\n"), allow_empty=True)],
                 mode="refresh", revision="test").snapshot_id
    summary, rows = freshness_report(db)
    assert summary.sealed_id == first and summary.scope_status == "REVIEW_CANDIDATE"
    assert summary.selected == 2 and summary.expected_empty == 1 and summary.dated_retrievals == 0
    original = rows["MONITOR"]
    assert original.latest_period == "2020-02-01" and original.imported_utc
    assert original.retrieved_utc is None and original.freshness == "UNKNOWN"
    assert original.retrieval_evidence == "NO_RETRIEVAL_TIME" and original.due_utc is None
    assert rows["EMPTY"].coverage == "NO_ROWS" and rows["EMPTY"].freshness == "UNKNOWN"
    assert rows["EMPTY"].quality_status == "EXPECTED_EMPTY"

    monkeypatch.setattr(providers, "download", lambda *args: payload)
    replay = refresh(db, first, "FRED/MONITOR", live=True)
    assert replay["snapshot_id"] == first
    _, rows = freshness_report(db)
    assert rows["MONITOR"].freshness == "FRESH" and rows["MONITOR"].latest_period == original.latest_period
    assert rows["MONITOR"].parse_id == original.parse_id

    def age(days):
        db.execute("UPDATE ingest.acquisition SET retrieved_utc=DATEADD(day,?,SYSUTCDATETIME()) WHERE run_id=?",
                   days, replay["run_id"])
        return freshness_report(db)[1]["MONITOR"]

    assert age(1).freshness == "INVALID_DATE"
    assert age(-10).freshness == "STALE"
    db.execute("INSERT quality.partition_policy(requested_id,max_age_days) VALUES (?,15)", original.requested_id)
    assert freshness_report(db)[1]["MONITOR"].freshness == "FRESH"
    db.execute("DELETE FROM quality.partition_policy WHERE requested_id=?", original.requested_id)
    db.execute("UPDATE quality.freshness_policy SET max_age_days=NULL,owner_name='fixture' WHERE provider='FRED'")
    manual = freshness_report(db)[1]["MONITOR"]
    assert manual.freshness == "MANUAL" and manual.policy_mode == "MANUAL_REVIEW" and not manual.needs_owner

    def unavailable(*args):
        raise RuntimeError("fixture outage")

    monkeypatch.setattr(providers, "download", unavailable)
    with pytest.raises(LoadError):
        refresh(db, first, "FRED/MONITOR", live=True)
    db.execute("CREATE USER report_reader WITHOUT LOGIN")
    db.execute("ALTER ROLE research_builder ADD MEMBER report_reader")
    db.execute("EXECUTE AS USER='report_reader'")
    try:
        summary, rows = freshness_report(db)
        assert summary.failed_latest_attempts == 1
        failed = rows["MONITOR"]
        assert failed.health_status == "REFRESH_FAILED" and failed.retrieved_utc == manual.retrieved_utc
        assert not db.execute("SELECT HAS_PERMS_BY_NAME('ingest.asset','OBJECT','SELECT')").fetchval()
    finally:
        db.execute("REVERT")
