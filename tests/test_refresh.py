"""Independent partition refreshes. All provider calls are simulated."""
from hashlib import sha256
from io import BytesIO
import json
from types import SimpleNamespace

import pandas as pd
import pytest

from test_ingestion import catalog
from research_data import providers
from research_data.importer import Request, Source, LoadError, load
from research_data.refresh import parse, refresh, scope
from research_data.validator import Invalid


def frame(period,value,cik=100):
    return json.dumps(dict(taxonomy="dei",tag="EntityPublicFloat",uom="USD",ccp=period,
                           data=[dict(cik=cik,accn="001",entityName="Firm",end="2020-01-01",val=value)])).encode()


def cases(v):
    x = BytesIO()
    pd.DataFrame({"SOC Code":["11-1011"],"AIOE":[v]}).to_excel(x,sheet_name="Appendix A",index=False)
    return [
        ("FRED","UNRATE","series_observation",f"date,value\n2020-01-01,{v}\n".encode()),
        ("SEC","dei_EntityPublicFloat_USD_CY2020Q1I","sec_fact",frame("CY2020Q1I",v)),
        ("SEC","fsds_sub_2013q1","sec_industry",f"cik,name,sic\n1,F,100{v}\n1,F,100{v}\n".encode()),
        ("YC","yc_all","yc_company",json.dumps([dict(id=1,name="A",batch="Summer 2018",team_size=v,
          top_company=False,status="Active",industry="A",launched_at=10)]).encode()),
        ("Census","benchmark2022","census_cell",f"NAICS2017,YEAR,RCPTOT,VALADD,PAYANN,CSTMTOT,us\n11,2019,{v},3,4,5,1\n".encode()),
        ("Yahoo","yahoo_AAL_tr","price",f"date,close\n2020-01-02,{v}\n".encode()),
        ("Stooq","stooq_aal_us","price",f"Date,Close\n2020-01-02,{v}\n".encode()),
        ("Delisted","delisted_prices","price",f"date,close,ticker,source\n2020-01-02,{v},ABC,ref\n".encode()),
        ("Ritter","ritter_t9_unprofitable_ipos","ipo_stat",f"year,n_ipos,pct_eps_negative\n2020,{v},30\n".encode()),
        ("OWID","owid_energy","energy",f"country,year,iso_code,solar_electricity,solar_share_elec\nWorld,2020,,{v},1\n".encode()),
        ("OEWS","national_2025","employment",f"occ_code,title,emp,wage\n11-1011,CEO,{v},10\n".encode()),
        ("SOC","soc_2010_2018","soc_link",f"soc2010,soc2018\n11-1011,11-101{v}\n".encode()),
        ("ONET","onet_scores","occupation_score",f"soc,automation,computer,repetitive\n11-1011,{v},2,3\n".encode()),
        ("AIOE","AIOE_DataAppendix","ai_exposure",x.getvalue()),
        ("BLS","CUUR0000SEEB01","series_observation",f"date,value\n2020-01-01,{v}\n".encode())]


def seed(provider,name,target,data):
    row = SimpleNamespace(provider=provider,logical_name=name,destination=target,source_rows=0,
                          content_hash=sha256(data).digest())
    return Source(provider,name,target,lambda b:parse(row,b),"economic-v1" if target=="series_observation"
                  else "test-v1",fetch=lambda:data)


def test_independent_refreshes(catalog,tmp_path,monkeypatch):
    db = catalog
    initial = cases(1)
    requests = [Request(seed(*case)) for case in initial[:-1]]
    prefix = [seed("FRED",key,"series_observation",b"date,value\r\n")
              for key in ("CUUR0000SEEB01","CUSR0000SEEB01")]
    requests.append(Request(prefix[0],(prefix[1],seed(*initial[-1]))))
    requests.append(Request(seed("SEC","dei_EntityPublicFloat_USD_CY2020Q2I","sec_fact",frame("CY2020Q2I",1,101))))
    parent = load(db,requests,revision="test",mode="refresh").snapshot_id
    first = parent
    db.execute("CREATE USER refresh_probe WITHOUT LOGIN")
    db.execute("ALTER ROLE research_loader ADD MEMBER refresh_probe")
    db.execute("EXECUTE AS USER='refresh_probe'")
    try:
        assert len(scope(db,parent))==16
        for provider,name,target,data in cases(2):
            key = provider+"/"+name
            path = tmp_path/(name+".dat")
            path.write_bytes(data)
            before = scope(db,parent)
            kwargs = dict(path=path,sha256=sha256(data).hexdigest(),allow_withdrawals=target=="soc_link")
            result = refresh(db,parent,key,**kwargs)
            assert result["changed"] and result["unrelated_unchanged"]==15
            assert result["source_sha256"]==kwargs["sha256"]
            assert before[key].parse_id==scope(db,parent)[key].parse_id
            parent = result["snapshot_id"]
            repeated = refresh(db,parent,key,**kwargs)
            assert not repeated["changed"] and repeated["snapshot_id"]==parent
            assert repeated["rows"]==0 and repeated["revision"]["unchanged"]>0
            assert repeated["run_id"]!=result["run_id"]
        calls = []
        def fetch(provider,name,target):
            calls.append((provider,name))
            return b"date,value\n2020-01-01,5\n"
        monkeypatch.setattr(providers,"download",fetch)
        with pytest.raises(Invalid,match="parent_changed"):
            refresh(db,first,"FRED/UNRATE",live=True)
        with pytest.raises(Invalid,match="unknown_dataset"):
            refresh(db,parent,"FRED/MISSING",live=True)
        assert not calls
        parent = refresh(db,parent,"FRED/UNRATE",live=True)["snapshot_id"]
        assert calls==[("FRED","UNRATE")]
        for name,payload in [("UNRATE",b"date,value\n"),
                             ("UNRATE",b"date,value\n2020-01-01,1\n2020-01-01,2\n"),
                             ("dei_EntityPublicFloat_USD_CY2020Q2I",frame("CY2020Q2I",2))]:
            path = tmp_path/(name+".csv")
            path.write_bytes(payload)
            with pytest.raises(LoadError):
                refresh(db,parent,("FRED/" if name=="UNRATE" else "SEC/")+name,
                        path=path,sha256=sha256(payload).hexdigest())
            assert db.execute("SELECT MAX(snapshot_id) FROM ingest.snapshot").fetchval()==parent
    finally:
        db.execute("REVERT")
    assert db.execute("SELECT COUNT(*) FROM stage.input_row").fetchval()==0
    assert db.execute("SELECT amount FROM research.economic_indicator WHERE logical_name='UNRATE' AND snapshot_id=?",first).fetchval()==1
    assert db.execute("SELECT amount FROM research.economic_indicator WHERE logical_name='UNRATE' AND snapshot_id=?",parent).fetchval()==5


def test_provider_contract(monkeypatch):
    monkeypatch.setenv("FRED_API_KEY","test-secret")
    def respond(method,url,**options):
        assert "test-secret" not in url and options["timeout"] and not options["allow_redirects"]
        return SimpleNamespace(status_code=200,json=lambda:dict(count=1,observations=[
            dict(date="2020-01-01",value="4")]))
    monkeypatch.setattr(providers.requests,"request",respond)
    assert providers.download("FRED","UNRATE","series_observation")==b"date,value\r\n2020-01-01,4\r\n"
    with pytest.raises(Invalid,match="file_required"):
        providers.download("Ritter","ritter_t9_unprofitable_ipos","ipo_stat")


def test_empty_replay_requires_exact_bytes():
    data = b"date,close\r\n"
    row = SimpleNamespace(logical_name="yahoo_TEST_px",destination="price",source_rows=0,
                          content_hash=sha256(data).digest())
    assert list(parse(row,data))==[]
    with pytest.raises(Invalid,match="coverage_loss"):
        list(parse(row,b"unexpected,header\n"))


def test_live_formats(monkeypatch):
    monkeypatch.setenv("SEC_USER_AGENT","test-contact")
    monkeypatch.setenv("CENSUS_API_KEY","fixture")
    monkeypatch.setattr(providers.time,"sleep",lambda n:None)
    def respond(url,**kwargs):
        if "bls.gov" in url:
            y = kwargs["json"]["startyear"]
            return SimpleNamespace(json=lambda:dict(status="REQUEST_SUCCEEDED",Results=dict(series=[
                dict(seriesID="CUUR0000SEEB01",data=[dict(year=y,period="M01",value="9"),
                                                    dict(year=y,period="M13",value="12")])])))
        if "census.gov" in url:
            return SimpleNamespace(json=lambda:[kwargs["params"]["get"].split(",")+["us"],
                                                 ["11","2019","1","3","4","5","1"]])
        if "stooq.com" in url:
            return SimpleNamespace(content=b"Date,Open,Close\n2020-01-02,10,20\n")
        if "sec.gov" in url:
            assert kwargs["headers"]["User-Agent"]=="test-contact"
            return SimpleNamespace(content=frame("CY2020Q1I",3))
        return SimpleNamespace(content=b"provider bytes")
    monkeypatch.setattr(providers,"request",respond)
    assert b"1997-01-01,9" in providers.download("BLS","CUUR0000SEEB01","series_observation")
    assert b"11,2019" in providers.download("Census","benchmark2022","census_cell")
    assert b"2020-01-02,20" in providers.download("Stooq","stooq_aal_us","price")
    assert providers.download("SEC","dei_EntityPublicFloat_USD_CY2020Q1I","sec_fact")==frame("CY2020Q1I",3)
    assert providers.download("YC","yc_all","yc_company")==b"provider bytes"
    assert providers.download("OWID","owid_energy","energy")==b"provider bytes"
    import yfinance
    def history(**kw):
        assert kw["auto_adjust"] and kw["timeout"]
        return pd.DataFrame({"Close":[5.5]},index=pd.to_datetime(["2020-01-02"]))
    monkeypatch.setattr(yfinance,"Ticker",lambda name:SimpleNamespace(history=history))
    assert b"2020-01-02,5.5" in providers.download("Yahoo","yahoo_AAL_tr","price")


def test_retries_are_bounded(monkeypatch):
    attempts = []
    def fail(*args,**kwargs):
        attempts.append(1)
        return SimpleNamespace(status_code=503)
    monkeypatch.setattr(providers.requests,"request",fail)
    monkeypatch.setattr(providers.time,"sleep",lambda n:None)
    from research_data.importer import acquire
    src = Source("YC","yc_all","yc_company",json.loads,"1",
                 fetch=lambda:providers.download("YC","yc_all","yc_company"))
    with pytest.raises(TimeoutError):
        acquire(src,"refresh")
    assert len(attempts)==3


def test_incremental_history(catalog,tmp_path):
    db = catalog
    key = "FRED/TEST_HISTORY"
    target = "series_observation"
    original = b"date,value\r\n2021-01-01,1\r\n2021-02-01,2\r\n"
    src = seed("FRED","TEST_HISTORY",target,original)
    first = load(db,[Request(src)],revision="test",mode="refresh").snapshot_id
    path = tmp_path/"TEST_HISTORY.csv"

    def apply(parent,payload,**options):
        path.write_bytes(payload)
        return refresh(db,parent,key,path=path,sha256=sha256(payload).hexdigest(),**options)

    def values(sid):
        return [r[0] for r in db.execute("""SELECT value_token FROM research.economic_indicator
           WHERE snapshot_id=? AND logical_name='TEST_HISTORY' ORDER BY observed_on""",sid)]

    delta = b"date,value\n2021-02-01,9\n2021-03-01,3\n"
    result = apply(first,delta,delta=True)
    second = result["snapshot_id"]
    assert result["revision"]==dict(unchanged=1,added=1,revised=1,withdrawn=0,mode="delta")
    assert values(first)==["1","2"] and values(second)==["1","9","3"]
    assert db.execute("SELECT delta_sha256 FROM lineage.refresh_revision WHERE run_id=?",
                      result["run_id"]).fetchval()==sha256(delta).digest()
    prior = db.execute("SELECT old_value,new_value FROM lineage.fact_change WHERE run_id=? AND kind='revised'",
                       result["run_id"]).fetchone()
    assert [json.loads(v)["value_token"] for v in prior]==["2","9"]
    repeat = apply(second,delta,delta=True)
    assert repeat["rows"]==0 and repeat["snapshot_id"]==second
    with pytest.raises(LoadError,match="duplicate_business_key"):
        apply(second,delta+b"2021-02-01,8\n",delta=True)
    replacement = b"date,value\n2021-02-01,9\n2021-03-01,3\n2021-04-01,4\n"
    # An addition masking a withdrawal must be caught even when row counts match.
    with pytest.raises(LoadError,match="withdrawal_requires_review") as refused:
        apply(second,replacement)
    assert db.execute("SELECT MAX(snapshot_id) FROM ingest.snapshot").fetchval()==second
    assert db.execute("SELECT COUNT(*) FROM lineage.refresh_revision WHERE run_id=?",
                      refused.value.run_id).fetchval()==0
    assert db.execute("SELECT COUNT(*) FROM stage.input_row").fetchval()==0
    reviewed = apply(second,replacement,allow_withdrawals=True)
    assert reviewed["revision"]==dict(unchanged=2,added=1,revised=0,withdrawn=1,mode="full")
    third = reviewed["snapshot_id"]
    reprocessed = refresh(db,third,key,reparse="correction-v2")
    fourth = reprocessed["snapshot_id"]
    assert fourth!=third and reprocessed["source_sha256"]==reviewed["source_sha256"]
    assert reprocessed["revision"]==dict(unchanged=3,added=0,revised=0,withdrawn=0,mode="reparse")
    assert values(first)==["1","2"] and values(second)==["1","9","3"]
    assert values(third)==values(fourth)==["9","3","4"]
    assert db.execute("SELECT COUNT(*) FROM lineage.revision_history WHERE requested_id=?",
                      scope(db,first)[key].requested_id).fetchval()==4
    import pyodbc
    for statement in ("UPDATE raw.series_observation SET amount=100 WHERE parse_id=?",
                      "DELETE FROM raw.series_observation WHERE parse_id=?"):
        with pytest.raises(pyodbc.Error,match="51124"):
            db.execute(statement,scope(db,first)[key].parse_id)
    assert values(first)==["1","2"]


def test_price_delta_order_and_missing_dates():
    from research_data.revisions import merge_csv
    prior = b"date,close\n2020-01-02,50\n2020-01-04,60\n"
    added = b"date,close\n2020-01-03,54\n2020-01-04,61\n"
    assert merge_csv(prior,added,"price").splitlines()==[
        b"date,close",b"2020-01-02,50",b"2020-01-03,54",b"2020-01-04,61"]
    with pytest.raises(Invalid,match="unsupported_delta"):
        merge_csv(prior,added,"energy")
