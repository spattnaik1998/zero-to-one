"""Cache-to-SQL checks are opt-in and only compare the retained SEC vintage."""
import hashlib
import json
import os
from contextlib import contextmanager
from pathlib import Path

import pandas as pd
import pytest

from research_data.database import connect
from research_data import sec_import, sec_reader
from research_data.sec_import import parse_frame, source
from research_data.validator import Invalid

FRAME = "dei_EntityPublicFloat_USD_CY2022Q1I"


def frame_source(tmp_path, quarter, *rows):
    code = f"CY2022Q{quarter}I"
    path = tmp_path / f"dei_EntityPublicFloat_USD_{code}.json"
    payload = json.dumps(dict(taxonomy="dei", tag="EntityPublicFloat", uom="USD",
                              ccp=code, data=rows)).encode()
    path.write_bytes(payload)
    return source(path, hashlib.sha256(payload).hexdigest(), len(rows))


FACT = dict(cik=1750, entityName="Example", accn="0000001750-22-000001",
            end="2022-03-31", val=100)


@pytest.mark.parametrize("across_frames", [False, True])
@pytest.mark.parametrize("amount,code", [(100.0, "duplicate_sec_fact"),
                                         (101, "conflicting_sec_fact")])
def test_duplicate_prevents_database_access(tmp_path, monkeypatch, across_frames, amount, code):
    repeat = dict(FACT, val=amount, entityName="Renamed")
    if across_frames:
        inputs = [frame_source(tmp_path, 1, FACT), frame_source(tmp_path, 2, repeat)]
    else:
        inputs = [frame_source(tmp_path, 1, FACT, repeat)]
    monkeypatch.setattr(sec_import, "inventory", lambda: inputs)
    monkeypatch.setattr(sec_import, "connect", lambda: pytest.fail("Reached SQL before rejection"))
    with pytest.raises(Invalid, match=f"^{code}$"):
        sec_import.migrate()


def test_distinct_sec_keys_and_repeated_preflight(tmp_path):
    inputs = [frame_source(tmp_path, 1, FACT, dict(FACT, cik=1751),
                           dict(FACT, accn="0000001750-22-000002"),
                           dict(FACT, end="2022-03-30"), dict(FACT, start="2022-01-01"))]
    sec_import.preflight(inputs)
    sec_import.preflight(inputs)


def test_blank_frame():
    assert list(parse_frame(FRAME,b'{"data":[]}')) == []


def test_reject_mislabelled_frame():
    with pytest.raises(Invalid, match="frame_mismatch"):
        list(parse_frame(FRAME,json.dumps(dict(taxonomy="dei",tag="other",uom="USD",
                                               ccp="CY2022Q1I",data=[{}])).encode()))


def test_blank_sic_and_leading_zeroes(tmp_path):
    data = b"cik,name,sic\n12,Firm,\n12,Firm,0111\n"
    s = source(tmp_path/"fsds_sub_2013q1.csv",hashlib.sha256(data).hexdigest(),2)
    assert [r["sic"] for r in s.parser(data)] == [None,"0111"]
    with pytest.raises(Invalid,match="source_changed"):
        s.parser(data+b"extra")


def test_numeric_and_screening_replication(monkeypatch):
    from datetime import date
    reader = object.__new__(sec_reader.SecReader)
    monkeypatch.setattr(reader, "_rows", lambda *args: [
        ("accession",123,"Grayscale®","US",date(2022,3,31),"123.5")])
    df = reader.frame("EntityPublicFloat","CY2022Q1I",tax="dei")
    assert df.iloc[0].entityName == "GrayscaleÂ®"
    assert df.iloc[0].val == 123.5


@pytest.mark.skipif(os.getenv("THIEL_SEC_TESTS")!="1",reason="requires the retained snapshot and original files")
def test_builder_and_consumers(monkeypatch):
    import thiel_common as tc

    with connect() as db:
        db.execute("BEGIN TRANSACTION")
        try:
            db.execute("CREATE USER sec_probe WITHOUT LOGIN")
            db.execute("ALTER ROLE research_builder ADD MEMBER sec_probe")
            db.execute("EXECUTE AS USER='sec_probe'")
            try:
                @contextmanager
                def builder():
                    yield db
                with monkeypatch.context() as patch:
                    patch.setattr(sec_reader,"connect",builder)
                    with pytest.raises(LookupError):
                        sec_reader.SecReader(1)
                    reader = sec_reader.SecReader(2)
                    assert len(reader.inputs)==278
                    assert sum(n==0 for _,_,n in reader.inputs.values())==17
                    assert len(reader.sic(("2013q1","2017q1","2021q1","2025q1")))==11031
                    assert len(reader.frame("Revenues","CY2014"))>0
                    with pytest.raises(LookupError):
                        reader.frame("Revenues","CY1900")
                    assert db.execute("SELECT HAS_PERMS_BY_NAME('raw.sec_fact','OBJECT','SELECT')").fetchval() in (None,0)
            finally:
                db.execute("REVERT")
        finally:
            db.execute("ROLLBACK TRANSACTION")

    def extra_inputs():
        return (tc.cash_flows(range(2015,2026)),
                tc.annual_tag("SellingGeneralAndAdministrativeExpense",range(2011,2026),"sga"),
                tc.financial_panel(range(2011,2026)))

    monkeypatch.setattr(tc, "_need", lambda *args: pytest.fail("Uncached SEC request"))
    monkeypatch.setenv("THIEL_SEC_LEGACY","1")
    baseline = extra_inputs()
    monkeypatch.delenv("THIEL_SEC_LEGACY")
    monkeypatch.setenv("THIEL_SQL_SNAPSHOT","2")
    for a,b in zip(baseline,extra_inputs(),strict=True):
        pd.testing.assert_frame_equal(a,b,check_exact=True)
