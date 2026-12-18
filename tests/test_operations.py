"""Failure isolation and approval tests. Requires disposable SQL catalog."""
import pytest
from test_ingestion import catalog
from research_data import providers, database
from research_data.economic_reader import EconomicReader
from research_data.importer import LoadError, Request, load
from research_data.refresh import refresh
from test_refresh import seed


def test_failures_and_rollback(catalog,monkeypatch):
    import pyodbc
    db = catalog
    monkeypatch.delenv("THIEL_SQL_SNAPSHOT",raising=False)
    def publish(value):
        payload = f"date,value\n2021-01-01,{value}\n".encode()
        return load(db,[Request(seed("FRED","UNRATE","series_observation",payload))],
                    revision="test",mode="refresh").snapshot_id

    first = publish(1)
    db.execute("EXEC research.activate_snapshot ?,0,?",first,b"a"*32)
    second = publish(2)
    assert EconomicReader().snapshot_id==first
    with pytest.raises(pyodbc.Error,match="51133"):
        db.execute("EXEC research.activate_snapshot ?,?",second,first)
    with pytest.raises(pyodbc.Error,match="51131"):
        db.execute("EXEC research.activate_snapshot ?,0,?",second,b"b"*32)
    assert EconomicReader().snapshot_id==first
    db.execute("EXEC research.activate_snapshot ?,?,?",second,first,b"b"*32)
    pinned = EconomicReader()
    assert pinned.series("UNRATE").iloc[0]==2
    db.execute("EXEC research.activate_snapshot ?,?",first,second)
    assert EconomicReader().series("UNRATE").iloc[0]==1
    assert pinned.series("UNRATE").iloc[0]==2
    assert db.execute("SELECT COUNT(*) FROM research.snapshot_activation").fetchval()==3

    attempts = []
    def timeout(*args):
        attempts.append(1)
        raise TimeoutError("private diagnostic")
    monkeypatch.setattr(providers,"download",timeout)
    with pytest.raises(LoadError,match="acquisition") as exc:
        refresh(db,second,"FRED/UNRATE",live=True)
    assert len(attempts)==3 and "private" not in str(exc.value)
    for bad in (b"not,a,series\n",b"date,value\n",b"date,value\n2021-01-01,1\n2021-01-01,2\n"):
        monkeypatch.setattr(providers,"download",lambda *args:bad)
        with pytest.raises(LoadError):
            refresh(db,second,"FRED/UNRATE",live=True)
    assert db.execute("SELECT COUNT(*) FROM quality.validation_result WHERE state='failed'").fetchval()==4
    assert db.execute("SELECT COUNT(*) FROM stage.input_row").fetchval()==0
    assert database.approved_snapshot(db)==first
    assert db.execute("SELECT MAX(snapshot_id) FROM ingest.snapshot").fetchval()==second
    db.execute("CREATE USER operator_test WITHOUT LOGIN")
    db.execute("ALTER ROLE research_loader ADD MEMBER operator_test")
    db.execute("EXECUTE AS USER='operator_test'")
    try:
        assert not db.execute("SELECT HAS_PERMS_BY_NAME('research.activate_snapshot','OBJECT','EXECUTE')").fetchval()
    finally:
        db.execute("REVERT")
