import json
import os

import pandas as pd
import pytest

from research_data.market_import import census, inventory, parse, preflight, Source
from research_data.market_reader import MarketReader
from research_data.validator import Invalid


def test_census_suppression_zero_and_leading_zero():
    row = dict(NAICS2017="001",YEAR="2018",us="1",RCPTOT="0",VALADD="D",PAYANN="",CSTMTOT="3")
    facts = list(census(row,"benchmark2022"))
    assert facts[0]["amount"]=="0" and facts[0]["industry_code"]=="001"
    assert facts[1]["amount"] is None and facts[1]["suppression_code"]=="D"
    assert facts[2]["suppression_code"]=="blank"


def test_duplicate_quote_and_distinct_basis(tmp_path):
    def make(basis):
        name = "yahoo_TEST_"+basis
        p = tmp_path/name
        p.write_bytes(b"date,close\n2020-01-02,1.23\n")
        return Source("Yahoo",name,"price",lambda b:parse("price",name,b),"v1",p,expected_rows=1)
    a,b = make("tr"),make("px")
    assert preflight([a,b])==2
    with pytest.raises(Invalid,match="duplicate_price"):
        preflight([a,a])


def test_unavailable_input_never_becomes_empty_quote():
    reader = MarketReader.__new__(MarketReader)
    reader.inputs = {}
    with pytest.raises(LookupError):
        reader.close("yahoo_NONE_tr","NONE")


@pytest.mark.skipif(os.getenv("THIEL_MARKET_TESTS")!="1",reason="local retained files and SQL required")
def test_snapshot_reads():
    with pytest.raises(LookupError):
        MarketReader(2)
    reader = MarketReader(3)
    assert len(reader.inputs)==48
    for s in inventory():
        if s.target=="price":
            d = reader.prices(s.name)
            if s.expected_rows==0:
                assert d.empty
                continue
            raw = pd.read_csv(s.path,parse_dates=["date"])
            pd.testing.assert_frame_equal(d[raw.columns],raw,check_exact=True)
        elif s.target=="census_cell":
            pd.testing.assert_frame_equal(reader.census(s.name),pd.read_csv(s.path,dtype=str))
        elif s.target=="ipo_stat":
            pd.testing.assert_frame_equal(reader.ritter(s.name),pd.read_csv(s.path,comment="#"),check_exact=True)
        elif s.target=="energy":
            d = reader.energy()
            pd.testing.assert_frame_equal(d,pd.read_csv(s.path,usecols=d.columns)[d.columns])
        else:
            d = reader.yc()
            pd.testing.assert_frame_equal(d,pd.DataFrame(json.loads(s.path.read_bytes()))[d.columns])
    assert reader.used==set(reader.inputs)


@pytest.mark.skipif(os.getenv("THIEL_MARKET_TESTS")!="1",reason="local SQL required")
def test_sealed_views_only():
    from research_data.database import connect
    from research_data.market_reader import VIEWS

    with connect() as db:
        db.execute("BEGIN TRANSACTION")
        try:
            db.execute("CREATE USER stage26_probe WITHOUT LOGIN")
            db.execute("ALTER ROLE research_builder ADD MEMBER stage26_probe")
            db.execute("EXECUTE AS USER='stage26_probe'")
            try:
                assert db.execute("SELECT COUNT(*) FROM research.market_input WHERE snapshot_id=3").fetchval()==48
                for table in VIEWS:
                    assert db.execute(f"SELECT TOP 1 row_no FROM research.{table} WHERE snapshot_id=3").fetchval()
                    assert db.execute("SELECT HAS_PERMS_BY_NAME(?, 'OBJECT','SELECT')",
                                      "raw."+table).fetchval() in (None,0)
            finally:
                db.execute("REVERT")
        finally:
            db.execute("ROLLBACK TRANSACTION")
