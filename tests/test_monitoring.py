"""Opt-in SQL monitoring checks using a disposable catalog."""
from hashlib import sha256

import pytest

from test_ingestion import catalog
from research_data.importer import Request, Source, LoadError, load
from research_data.economic_import import parser
from research_data.refresh import refresh
from research_data import providers


def test_monitoring(catalog, monkeypatch):
    db = catalog
    initial = b"date,value\n2020-01-01,1\n2020-02-01,.\n"
    def source(name, data):
        return Source("FRED",name,"series_observation",parser(name,"FRED",sha256(data).hexdigest()),
                      "economic-v1",fetch=lambda:data,retained=True)
    first = load(db,[Request(source("MONITOR",initial)),
                     Request(source("EMPTY",b"date,value\n"),allow_empty=True)],
                 mode="refresh",revision="test").snapshot_id

    def health(name="MONITOR"):
        return db.execute("SELECT * FROM research.data_health WHERE logical_name=?",name).fetchone()

    record = health()
    assert record.freshness=="UNKNOWN" and record.health_status=="UNKNOWN"
    assert record.null_values==1 and record.quality_status=="PASS"
    assert health("EMPTY").health_status=="EXPECTED_EMPTY"
    db.execute("INSERT quality.partition_policy(requested_id,min_rows) VALUES (?,3)",record.requested_id)
    assert health().quality_status=="INCOMPLETE"
    db.execute("UPDATE quality.partition_policy SET min_rows=1")
    db.execute("""INSERT ingest.source_input(provider,request_key,logical_name,parameters)
                  VALUES ('FRED',HASHBYTES('SHA2_256','absent'),'ABSENT','{}')""")
    db.execute("""INSERT quality.partition_policy(requested_id)
                  SELECT input_id FROM ingest.source_input WHERE logical_name='ABSENT'""")
    assert health("ABSENT").health_status=="MISSING"

    monkeypatch.setattr(providers,"download",lambda *args:initial)
    replay = refresh(db,first,"FRED/MONITOR",live=True)
    assert replay["snapshot_id"]==first and health().health_status=="HEALTHY"
    db.execute("UPDATE ingest.acquisition SET retrieved_utc=DATEADD(day,-10,SYSUTCDATETIME()) WHERE run_id=?",
               replay["run_id"])
    assert health().health_status=="STALE"
    db.execute("UPDATE quality.partition_policy SET max_age_days=15 WHERE requested_id=?",record.requested_id)
    assert health().freshness=="FRESH"
    def down(*args):
        raise RuntimeError("private failure")
    monkeypatch.setattr(providers,"download",down)
    with pytest.raises(LoadError):
        refresh(db,first,"FRED/MONITOR",live=True)
    assert health().health_status=="REFRESH_FAILED" and health().failure_code=="acquisition"
    monkeypatch.setattr(providers,"download",lambda *args:initial+b"2020-02-01,5\n")
    with pytest.raises(LoadError):
        refresh(db,first,"FRED/MONITOR",live=True)
    assert health().last_rejected_rows==1
    monkeypatch.setattr(providers,"download",lambda *args:initial+b"2020-03-01,5\n")
    result = refresh(db,first,"FRED/MONITOR",live=True)
    assert health().snapshot_id==result["snapshot_id"] and health().health_status=="ROW_CHANGE"
    assert health().row_change_pct==50 and health().last_rejected_rows==0
    assert health("EMPTY").health_status=="EXPECTED_EMPTY"
    db.execute("CREATE USER health_reader WITHOUT LOGIN")
    db.execute("ALTER ROLE research_builder ADD MEMBER health_reader")
    db.execute("EXECUTE AS USER='health_reader'")
    try:
        assert health().source_rows==3
        assert db.execute("SELECT COUNT(*) FROM quality.validation_result WHERE state='failed'").fetchval()==2
        assert not db.execute("SELECT HAS_PERMS_BY_NAME('ingest.asset','OBJECT','SELECT')").fetchval()
    finally:
        db.execute("REVERT")
