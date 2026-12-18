"""Stage 2.7 labor input integrity, snapshot isolation and grouping checks."""
import hashlib
import json
import os

import pandas as pd
import pytest

from research_data.database import connect
from research_data.importer import Source
from research_data.labor_import import ROOT, inventory, parse, preflight, Invalid
from research_data.labor_reader import LaborReader

local = pytest.mark.skipif(os.getenv("THIEL_LABOR_TESTS")!="1",reason="retained SQL labor snapshot required")


def test_crosswalk_accepts_splits_and_merges_but_rejects_duplicate_edges(tmp_path):
    path = tmp_path/"links.csv"
    data = b"soc2010,soc2018\n11-1001,11-1001\n11-1001,11-1002\n11-1002,11-1002\n"
    path.write_bytes(data)
    s = Source("SOC","links","soc_link",lambda b:parse("soc_link","links",b),"1",path,expected_rows=3)
    assert preflight([s])==3
    path.write_bytes(data+b"11-1002,11-1002\n")
    with pytest.raises(Invalid,match="duplicate_labor_key"):
        preflight([s])


def test_invalid_soc_and_task_range():
    with pytest.raises(Invalid,match="invalid_soc"):
        list(parse("soc_link","links",b"soc2010,soc2018\n123,11-1001\n"))
    with pytest.raises(Invalid,match="score_range"):
        list(parse("occupation_score","onet_scores",b"soc,computer,automation,repetitive\n11-1001,2,6,1\n"))


def test_unreported_wage_is_not_zero():
    r, = parse("employment","national_2014",b"occ_code,title,emp,wage\n11-1001,Example,10,\n")
    assert r["annual_wage"] is None and r["soc_edition"]==2010


@local
def test_payloads_and_lineage():
    sources,archives = inventory()
    assert preflight(sources)==6476
    with connect() as db:
        rows = db.execute("""SELECT i.logical_name,i.parameters,i.source_rows,i.content_hash,
                HASHBYTES('SHA2_256',a.payload)
            FROM research.labor_input i JOIN ingest.parsed_asset p ON p.parse_id=i.parse_id
            JOIN ingest.asset a ON a.asset_id=p.asset_id WHERE i.snapshot_id=4""").fetchall()
        assert len(rows)==6
        for s in sources:
            row, = [r for r in rows if r[0]==s.name]
            assert json.loads(row[1])==s.params and row[2]==s.expected_rows
            assert row[3]==row[4]==hashlib.sha256(s.path.read_bytes()).digest()
        for name,r in archives.items():
            digest = hashlib.sha256((ROOT/r["relative_path"]).read_bytes()).digest()
            assert digest.hex()==r["sha256"]
            assert db.execute("""SELECT HASHBYTES('SHA2_256',a.payload)
                FROM ingest.asset a JOIN ingest.source_input i ON a.input_id=i.input_id
                WHERE i.provider='LaborArchive' AND i.logical_name=? AND a.content_hash=?""",
                name,digest).fetchval()==digest
        assert db.execute("""SELECT COUNT(*) FROM
            (SELECT requested_id,parse_id FROM ingest.selection WHERE snapshot_id=3
             EXCEPT SELECT requested_id,parse_id FROM ingest.selection WHERE snapshot_id=4) q""").fetchval()==0


@local
def test_exact_inputs_and_weighted_coverage():
    import thiel_common as tc
    with pytest.raises(LookupError):
        LaborReader(3)
    reader = LaborReader(4)
    assert reader.latest([2026,2025])==2025
    with pytest.raises(LookupError):
        reader.employment(2026)
    raw = ROOT/"data/raw"
    x = reader.crosswalk()
    pd.testing.assert_frame_equal(x,pd.read_csv(raw/"oews/soc_2010_2018.csv",dtype=str))
    assert x.soc2010.duplicated().any() and x.soc2018.duplicated().any()
    pd.testing.assert_frame_equal(reader.onet(),pd.read_csv(raw/"onet/onet_scores.csv",index_col="soc"),
                                  check_exact=True)
    expected = pd.read_excel(raw/"aioe/AIOE_DataAppendix.xlsx",sheet_name="Appendix A").set_index("SOC Code")
    pd.testing.assert_series_equal(reader.exposure(),expected.AIOE,check_exact=True)
    surveys = {y:reader.employment(y) for y in (2014,2022,2025)}
    a,b = tc.soc_groups(surveys[2014].occ_code,pd.concat([surveys[y].occ_code for y in (2022,2025)]),x)
    for year,d in surveys.items():
        pd.testing.assert_frame_equal(d,pd.read_csv(raw/f"oews/national_{year}.csv"),check_exact=True)
        groups = d.occ_code.map(a if year==2014 else b)
        assert groups.notna().all() and d.groupby(groups).emp.sum().sum()==d.emp.sum()
    assert len(set(a.values()) & set(b.values()))>=772


@local
def test_view_permissions():
    with connect() as db:
        db.execute("BEGIN TRANSACTION")
        try:
            db.execute("CREATE USER labor_probe WITHOUT LOGIN")
            db.execute("ALTER ROLE research_builder ADD MEMBER labor_probe")
            db.execute("EXECUTE AS USER='labor_probe'")
            try:
                for table in ("employment","occupation_score","soc_link","ai_exposure"):
                    assert db.execute(f"SELECT TOP 1 row_no FROM research.{table} WHERE snapshot_id=4").fetchval()
                    assert not db.execute("SELECT HAS_PERMS_BY_NAME(?, 'OBJECT','SELECT')","raw."+table).fetchval()
            finally:
                db.execute("REVERT")
        finally:
            db.execute("ROLLBACK TRANSACTION")
