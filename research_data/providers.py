"""Explicit operator-only downloads for existing research partitions."""
import csv
from datetime import date
import io
import os
import time

import requests

from .validator import Invalid

LIVE = {"FRED","BLS","YC","OWID","Yahoo","Stooq","Census"}


def supported(provider, target):
    return provider in LIVE or (provider=="SEC" and target=="sec_fact")


def credential(name):
    value = os.environ.get(name)
    if not value:
        raise Invalid("missing_credential")
    return value


def request(url, **kwargs):
    # A fixed host and no redirects keep provider credentials confined to that host.
    try:
        result = requests.request("POST" if "json" in kwargs else "GET",url,
                                  timeout=(10,90),allow_redirects=False,**kwargs)
    except (requests.Timeout,requests.ConnectionError):
        raise TimeoutError from None
    except requests.RequestException:
        raise Invalid("provider_failure") from None
    if result.status_code==429 or 500<=result.status_code<600:
        raise TimeoutError
    if result.status_code!=200:
        raise Invalid("provider_failure")
    return result


def csv_bytes(rows):
    buf = io.StringIO(newline="")
    csv.writer(buf).writerows(rows)
    return buf.getvalue().encode("utf-8")


def download(provider, name, target):
    if not supported(provider,target):
        raise Invalid("file_required")
    if provider=="SEC":
        tax,tag,unit,frame = name.split("_")
        time.sleep(0.2)
        return request(f"https://data.sec.gov/api/xbrl/frames/{tax}/{tag}/{unit}/{frame}.json",
                       headers={"User-Agent":credential("SEC_USER_AGENT")}).content
    if provider=="YC":
        return request("https://raw.githubusercontent.com/yc-oss/api/main/companies/all.json").content
    if provider=="OWID":
        return request("https://raw.githubusercontent.com/owid/energy-data/master/owid-energy-data.csv").content
    if provider=="FRED":
        doc = request("https://api.stlouisfed.org/fred/series/observations",
                      params=dict(series_id=name,file_type="json",api_key=credential("FRED_API_KEY"))).json()
        values = doc["observations"]
        if int(doc["count"])!=len(values):
            raise Invalid("partial_response")
        return csv_bytes([["date","value"]]+[[r["date"],r["value"]] for r in values])
    if provider=="BLS":
        rows = [["date","value"]]
        end = date.today().year
        for start in range(1997,end+1,10):
            time.sleep(0.5)
            doc = request("https://api.bls.gov/publicAPI/v1/timeseries/data/",
                          json=dict(seriesid=[name],startyear=str(start),endyear=str(min(start+9,end)))).json()
            if doc["status"]!="REQUEST_SUCCEEDED":
                raise Invalid("provider_failure")
            series, = doc["Results"]["series"]
            if series["seriesID"]!=name:
                raise Invalid("series_mismatch")
            for r in series["data"]:
                if r["period"].startswith("M") and r["period"]!="M13":
                    rows.append([f"{r['year']}-{r['period'][1:]}-01",r["value"]])
        return csv_bytes(rows)
    if provider=="Census":
        if name=="benchmark2022":
            dataset = "timeseries/asm/benchmark2022"
            fields = "NAICS2017,YEAR,RCPTOT,VALADD,PAYANN,CSTMTOT"
        else:
            year = name[-4:]
            dataset = year+"/ecnsize"
            fields = f"NAICS{year},NAICS{year}_LABEL,CONCENFI,CONCENFI_LABEL,VAL_PCT,HHI,RCPTOT,FIRM"
        rows = request("https://api.census.gov/data/"+dataset,
                       params={"get":fields,"for":"us:*","key":credential("CENSUS_API_KEY")}).json()
        if rows[0]!=fields.split(",")+["us"]:
            raise Invalid("unexpected_header")
        return csv_bytes(rows)
    if provider=="Stooq":
        symbol = name.split("_",1)[1].replace("_",".")
        response = request("https://stooq.com/q/d/l/",params={"s":symbol,"i":"d"})
        rows = csv.DictReader(io.StringIO(response.content.decode("utf-8-sig")))
        return csv_bytes([["Date","Close"]]+[[r["Date"],r["Close"]] for r in rows])
    if provider=="Yahoo":
        import yfinance as yf
        _,ticker,basis = name.split("_")
        data = yf.Ticker(ticker).history(start="2010-01-01",auto_adjust=basis=="tr",
                                         timeout=30,raise_errors=True)
        return csv_bytes([["date","close"]]+[[day.date().isoformat(),str(v)]
                         for day,v in data.Close.dropna().items()])
    raise Invalid("unsupported_provider")
