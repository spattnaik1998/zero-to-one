"""Opt in with THIEL_INGEST_TESTS=1. SQL tests create and remove a unique local test catalog."""
from contextlib import closing
from dataclasses import replace
import json
import os
import uuid

import pytest

from research_data import database
from research_data.importer import Request, Source, LoadError, ingest, load, metadata, acquire
from research_data.validator import CONTRACTS, Invalid, validate

# pyodbc fixes pooling at the process's first connection, which may be opened
# by another test module before the disposable catalog fixture runs.
if os.getenv("THIEL_INGEST_TESTS") == "1":
    import pyodbc
    pyodbc.pooling = False


def sample(target):
    row = {}
    for k, spec in CONTRACTS[target].items():
        if spec.endswith("?"):
            continue
        row[k] = ("2025-01-01" if spec == "date" else 1 if spec.endswith("int")
                  else "1")
    if target == "series_observation":
        row["amount"] = "1"
    return row


@pytest.mark.parametrize("target", CONTRACTS)
def test_contracts(target):
    row = sample(target)
    assert validate(target, row)
    with pytest.raises(Invalid):
        validate(target, dict(row, unexpected=0))
    with pytest.raises(Invalid):
        validate(target, {})


@pytest.mark.parametrize("key,value", [("amount","1.0000000000000000001"),("amount","NaN"),
                                       ("amount",1.1),("observed_on","2025-02-30"),
                                       ("series_id","X"*81),("amount",None)])
def test_fail_before_sql_rounding(key, value):
    with pytest.raises(Invalid):
        validate("series_observation", dict(sample("series_observation"), **{key:value}))


def test_no_implicit_refresh(tmp_path):
    src = Source("fixture","series","series_observation",json.loads,"1",tmp_path/"missing",
                 fetch=lambda: b"[]")
    with pytest.raises(FileNotFoundError):
        acquire(src, "cache")
    assert acquire(src, "refresh")[0] == b"[]"
    with pytest.raises(Invalid):
        metadata(replace(src, params={"api_key":"private"}))


@pytest.fixture(scope="module")
def catalog():
    if os.getenv("THIEL_INGEST_TESTS") != "1":
        pytest.skip("requires disposable local SQL catalog")
    name = "ZeroToOneResearch_Test_" + uuid.uuid4().hex
    master = database.connection_string().replace("DATABASE=ZeroToOneResearch;", "DATABASE=master;")
    with closing(pyodbc.connect(master, autocommit=True)) as admin:
        admin.execute(f"CREATE DATABASE [{name}]")
        try:
            with pytest.MonkeyPatch.context() as patch:
                patch.setattr(database, "DATABASE", name)
                assert len(database.migrate()) == len(database.scripts())
                assert database.migrate() == []
                with database.connect() as conn:
                    assert conn.execute("SELECT DB_NAME()").fetchval() == name
                    yield conn
        finally:
            admin.execute(f"DROP DATABASE [{name}]")


def fixture(tmp_path, name, records, target="series_observation"):
    path = tmp_path / name
    path.write_text(json.dumps(records))
    return Source("fixture", name, target, json.loads, "1", path, media="application/json")


def test_all_targets_replay_and_roles(catalog, tmp_path):
    inputs = []
    for target in CONTRACTS:
        record = sample(target)
        if target == "occupation_score":
            record = [record, dict(record, dimension="other")]
        inputs.append(Request(fixture(tmp_path, target, [record], target)))
    catalog.execute("CREATE USER fixture_loader WITHOUT LOGIN")
    catalog.execute("ALTER ROLE research_loader ADD MEMBER fixture_loader")
    catalog.execute("EXECUTE AS USER='fixture_loader'")
    try:
        assert catalog.execute("SELECT HAS_PERMS_BY_NAME('raw.price','OBJECT','INSERT')").fetchval() in (0,None)
        first = load(catalog, inputs, revision="fixture")
        second = load(catalog, inputs, revision="fixture")
    finally:
        catalog.execute("REVERT")
    assert first.snapshot_id == second.snapshot_id and first.run_id != second.run_id
    assert first.facts == 13 and first.rows == 12
    for target in CONTRACTS:
        assert catalog.execute(f"SELECT COUNT(*) FROM raw.{target}").fetchval() == (2 if target=="occupation_score" else 1)


def test_revisions_fallback_and_batching(catalog, tmp_path):
    empty = fixture(tmp_path,"primary",[])
    row = sample("series_observation")
    alternative = fixture(tmp_path,"alternative",[row])
    request = Request(empty,(alternative,))
    before = ingest([request],revision="test")
    replacement = [dict(row, observed_on=f"{1900+i}-01-01", amount=str(i), value_token=str(i))
                   for i in range(120)]
    alternative.path.write_text(json.dumps(replacement))
    after = ingest([request],revision="test",batch_size=75)
    assert after.snapshot_id != before.snapshot_id
    for result, expected in [(before,1),(after,120)]:
        assert catalog.execute("SELECT COUNT(*) FROM research.economic_indicator WHERE snapshot_id=? AND logical_name='primary'",
                               result.snapshot_id).fetchval()==expected
    assert catalog.execute("SELECT COUNT(*) FROM stage.input_row").fetchval()==0


def test_failure_atomicity_and_retry(catalog, tmp_path):
    row = sample("series_observation")
    src = fixture(tmp_path,"bad",[row,dict(row,amount="NaN")])
    old = catalog.execute("SELECT MAX(snapshot_id) FROM ingest.snapshot").fetchval()
    with pytest.raises(LoadError) as caught:
        ingest([Request(src)],revision="test",batch_size=1)
    run = caught.value.run_id
    assert catalog.execute("SELECT row_no FROM quality.rejection WHERE run_id=?",run).fetchval()==2
    assert catalog.execute("SELECT state FROM ingest.run WHERE run_id=?",run).fetchval()=="failed"
    assert catalog.execute("SELECT COUNT(*) FROM stage.input_row WHERE run_id=?",run).fetchval()==0
    src.path.write_text(json.dumps([row,row]))
    with pytest.raises(LoadError, match="publication"):
        ingest([Request(src)],revision="test")
    assert catalog.execute("SELECT MAX(snapshot_id) FROM ingest.snapshot").fetchval()==old
    src.path.write_text(json.dumps([row]))
    assert ingest([Request(src)],revision="test").snapshot_id != old


def test_interrupted_and_empty(catalog,tmp_path):
    src = fixture(tmp_path,"interrupted",[])
    def stop(payload):
        yield sample("series_observation")
        raise InterruptedError("private diagnostic")
    with pytest.raises(LoadError, match="parse") as caught:
        ingest([Request(replace(src,parser=stop))],revision="test",batch_size=1)
    assert "private" not in str(caught.value)
    with pytest.raises(LoadError,match="empty_required_input"):
        ingest([Request(src)],revision="test")
    result = ingest([Request(src,allow_empty=True)],revision="test")
    assert result.rows == 0


def test_concurrent_refresh(catalog,tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    barrier = Barrier(2)
    def refresh(i):
        src = fixture(tmp_path,f"parallel{i}",[sample("series_observation")])
        def fetch():
            barrier.wait(timeout=10)
            return src.path.read_bytes()
        try:
            return ingest([Request(replace(src,fetch=fetch))],mode="refresh",revision="test")
        except LoadError as exc:
            return exc
    with ThreadPoolExecutor(2) as pool:
        outcomes = list(pool.map(refresh,range(2)))
    assert [r.code for r in outcomes if isinstance(r,LoadError)] == ["parent_changed"]
    assert catalog.execute("SELECT COUNT(*) FROM stage.input_row").fetchval()==0


def test_same_parser_cannot_silently_change_facts(catalog,tmp_path):
    src = fixture(tmp_path,"parser",[sample("series_observation")])
    first = ingest([Request(src)],revision="one")
    changed = replace(src,parser=lambda payload: [dict(json.loads(payload)[0],amount="99",value_token="99")])
    with pytest.raises(LoadError,match="publication"):
        ingest([Request(changed)],revision="two")
    after = ingest([Request(replace(changed,version="2"))],revision="two")
    assert after.snapshot_id != first.snapshot_id


def test_reader_cannot_write(catalog):
    catalog.execute("CREATE USER fixture_builder WITHOUT LOGIN")
    catalog.execute("ALTER ROLE research_builder ADD MEMBER fixture_builder")
    catalog.execute("EXECUTE AS USER='fixture_builder'")
    try:
        assert catalog.execute("SELECT COUNT(*) FROM research.economic_indicator").fetchval() >= 0
        for obj, permission in (("raw.price","INSERT"),("ingest.asset","SELECT"),
                                ("ingest.begin_run","EXECUTE")):
            assert catalog.execute("SELECT HAS_PERMS_BY_NAME(?,'OBJECT',?)",obj,permission).fetchval() in (None,0)
    finally:
        catalog.execute("REVERT")


def test_stale_run_cleanup(catalog):
    from research_data.importer import abandon
    run = catalog.execute("EXEC ingest.begin_run 'cache','crash'").fetchval()
    abandon(run)
    assert catalog.execute("SELECT failure_code FROM ingest.run_status WHERE run_id=?",run).fetchval()=="interrupted"


def test_csv_adapter():
    from research_data.importer import csv_parser
    parse = csv_parser(["a","b"],lambda row: row)
    assert list(parse(b'a,b\n1,"a,b"\n')) == [{"a":"1","b":"a,b"}]
    with pytest.raises(Invalid,match="unexpected_header"):
        list(parse(b"renamed,b\n1,2"))
    with pytest.raises(Invalid,match="wrong_column_count"):
        list(parse(b"a,b\n1,2,3"))


def test_large_binary_and_multiple_batches(catalog,tmp_path):
    from research_data.importer import csv_parser
    path = tmp_path/"fixtures.csv"
    path.write_bytes(b"old,new\n"+b"".join(f"{n:06},{n+1:06}\n".encode() for n in range(1050)))
    parser = csv_parser(["old","new"],lambda r: {"soc2010":r["old"],"soc2018":r["new"]})
    src = Source("fixture","large","soc_link",parser,"1",path,expected_rows=1050)
    result = ingest([Request(src)],revision="test")
    assert result.rows == 1050
    payload = catalog.execute("SELECT payload FROM ingest.asset a JOIN ingest.acquisition q "
                              "ON a.asset_id=q.asset_id WHERE q.run_id=?", result.run_id).fetchval()
    assert payload == path.read_bytes()
    with pytest.raises(LoadError,match="row_count"):
        ingest([Request(replace(src,expected_rows=1051))],revision="test")



def test_economic_revision_and_reader_permissions(catalog,tmp_path,monkeypatch):
    import hashlib
    from contextlib import contextmanager
    from research_data import economic_reader
    from research_data.economic_import import parser

    catalog.execute("CREATE USER economic_builder WITHOUT LOGIN")
    catalog.execute("ALTER ROLE research_builder ADD MEMBER economic_builder")

    @contextmanager
    def builder():
        with database.connect() as db:
            db.execute("EXECUTE AS USER='economic_builder'")
            try:
                yield db
            finally:
                db.execute("REVERT")

    monkeypatch.setattr(economic_reader, "connect", builder)

    def revision(token):
        path = tmp_path / "OPHNFB.csv"
        payload = f"date,value\n2020-01-01,{token}\n".encode()
        path.write_bytes(payload)
        parse = parser("OPHNFB","FRED",hashlib.sha256(payload).hexdigest())
        src = Source("FRED","OPHNFB","series_observation",parse,"1",path)
        return ingest([Request(src)],revision="fixture").snapshot_id

    first = revision("2.5")
    before = economic_reader.EconomicReader(first).series("OPHNFB")
    second = revision("3.5")
    assert first != second
    assert economic_reader.EconomicReader(first).series("OPHNFB").equals(before)
    assert before.iloc[0] == 2.5
    monkeypatch.delenv("THIEL_SQL_SNAPSHOT", raising=False)
    with pytest.raises(LookupError,match="No approved snapshot"):
        economic_reader.EconomicReader()
    catalog.execute("EXEC research.activate_snapshot ?,0,?",first,b"a"*32)
    assert economic_reader.EconomicReader().snapshot_id==first
    catalog.execute("EXEC research.activate_snapshot ?,?,?",second,first,b"b"*32)
    latest = economic_reader.EconomicReader()
    assert latest.snapshot_id == second and latest.series("OPHNFB").iloc[0] == 3.5
    with pytest.raises(LookupError,match="Missing required series"):
        latest.series("unavailable")
    with pytest.raises(LookupError,match="No economic data"):
        economic_reader.EconomicReader(second+1)

