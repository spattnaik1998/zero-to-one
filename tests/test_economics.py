import hashlib
from datetime import date
from decimal import Decimal

import pytest

from research_data.economic_import import parser, plan
from research_data.economic_reader import read_series
from research_data.importer import Source
from research_data.validator import Invalid


def parse(data, provider="FRED"):
    return list(parser("OPHNFB", provider, hashlib.sha256(data).hexdigest())(data))


@pytest.mark.parametrize("provider,marker", [("BLS","-"), ("FRED",".")])
def test_missing_marker_is_not_zero(provider, marker):
    rows = parse(f"date,value\n2020-01-01,{marker}\n2020-04-01,0\n".encode(), provider)
    assert rows[0]["amount"] is None and rows[0]["value_token"] == marker
    assert rows[1]["amount"] == "0" and rows[1]["missing_reason"] is None


def test_no_unverified_payload():
    with pytest.raises(Invalid,match="source_changed"):
        list(parser("OPHNFB","FRED","wrong")(b"date,value\n"))


@pytest.mark.parametrize("period,reason",[("2020-02-01","unexpected_period"),("2020-01-01","duplicate_date")])
def test_dates(period,reason):
    with pytest.raises(Invalid,match=reason):
        parse(f"date,value\n2020-01-01,0\n{period},1\n".encode())


def test_fallback_order():
    sources = {(provider,name):Source(provider,name,"series_observation",iter,"1",expected_rows=n)
               for provider,name,n in [("FRED","CUUR1",0),("FRED","CUSR1",0),("BLS","CUUR1",1)]}
    request, = plan(sources)
    assert [s.name for s in request.fallbacks] == ["CUSR1","CUUR1"]
    del sources["BLS","CUUR1"]
    with pytest.raises(Invalid,match="missing_fallback"):
        plan(sources)


def test_sql_reader_sorts_dates_and_preserves_missing_values_in_storage():
    origin = ("CUUR1","BLS","CUUR1",99)
    rows = [(*origin,date(2020,3,1),"3.50",Decimal("3.50"),None),
            (*origin,date(2020,2,1),"-",None,"provider_missing"),
            (*origin,date(2020,1,1),"0",Decimal(0),None)]
    series, sources = read_series(rows)
    assert list(series["CUUR1"]) == [0,3.5]
    assert sources["CUUR1"]["provider"] == "BLS"
    with pytest.raises(ValueError,match="Duplicate"):
        read_series(rows + rows)
    with pytest.raises(ValueError,match="Inconsistent"):
        read_series([(*origin,date(2020,3,1),"3.50",Decimal(4),None)])
