"""Reconstruct research inputs from one sealed SQL Server snapshot."""
from functools import lru_cache
import io
import os
import pandas as pd

from .database import connect

MEASURES = {"t9": ["n_ipos","pct_eps_negative"], "t15b": ["n_spacs","proceeds_bn"],
            "t16b": ["n_ipos","first_day_pct","bhr3_raw_pct","bhr3_market_adj_pct","bhr3_style_adj_pct"]}
VIEWS = {"yc_company", "census_cell", "price", "ipo_stat", "energy"}


class MarketReader:
    def __init__(self, snapshot=None):
        with connect() as db:
            if snapshot is None:
                snapshot = db.execute("SELECT MAX(snapshot_id) FROM research.market_input").fetchval()
            if not snapshot or not str(snapshot).isdigit():
                raise ValueError("Expected a sealed market snapshot")
            self.snapshot_id = int(snapshot)
            rows = db.execute("SELECT logical_name, destination, parse_id, source_rows "
                              "FROM research.market_input WHERE snapshot_id=?", self.snapshot_id).fetchall()
        self.inputs = {r[0]:tuple(r[1:]) for r in rows}
        if not rows or len(rows) != len(self.inputs):
            raise LookupError("Missing or ambiguous market inventory")
        self.used = set()

    def rows(self, name, target):
        if target not in VIEWS or name not in self.inputs or self.inputs[name][0] != target:
            raise LookupError(f"No sealed {target} input for {name}")
        _, parsed, count = self.inputs[name]
        with connect() as db:
            cur = db.execute(f"SELECT * FROM research.{target} WHERE snapshot_id=? AND parse_id=? "
                             "ORDER BY row_no", self.snapshot_id, parsed)
            data = pd.DataFrame.from_records(cur.fetchall(), columns=[d[0] for d in cur.description])
        if set(data.row_no) != set(range(1,count+1)):
            raise ValueError(f"Missing source rows for {name}")
        self.used.add(name)
        return data

    def yc(self):
        return self.rows("yc_all","yc_company").rename(columns={
            "yc_id":"id","company_name":"name","company_status":"status","launched_epoch":"launched_at"
        })[["id","name","batch","team_size","top_company","status","industry","launched_at"]]

    def census(self, name):
        d = self.rows(name,"census_cell")
        base = d.drop_duplicates("row_no").set_index("row_no")
        code = "NAICS"+str(base.naics_edition.iloc[0])
        result = pd.DataFrame({code:base.industry_code})
        if name == "benchmark2022":
            result["YEAR"] = base.survey_year.astype(str)
            fields = ["RCPTOT","VALADD","PAYANN","CSTMTOT"]
        else:
            result[code+"_LABEL"] = base.industry_label
            result["CONCENFI"] = base.concentration_code
            result["CONCENFI_LABEL"] = base.concentration_label
            fields = ["VAL_PCT","HHI","RCPTOT","FIRM"]
        values = d.pivot(index="row_no",columns="variable",values="value_token")
        if len(d) != len(base)*len(fields) or set(values) != set(fields):
            raise ValueError("Incomplete Census measures")
        result[fields] = values[fields].replace("",float("nan"))
        result["us"] = base.geography
        return result.reset_index(drop=True)

    def prices(self, name):
        d = self.rows(name,"price")
        # Use the original CSV float parser for bitwise-equivalent daily returns.
        lines = (f"{day},{price}" for day, price in zip(d.traded_on, d.close_token, strict=True))
        quotes = pd.read_csv(io.StringIO("date,close\n"+"\n".join(lines)), parse_dates=["date"])
        return quotes.assign(ticker=d.symbol, source=d.reference_note)

    def close(self, name, symbol):
        d = self.prices(name)
        if d.empty:
            return pd.Series(dtype=float, name=symbol)
        return d.set_index("date").close.dropna().rename(symbol)

    def ritter(self, name):
        d = self.rows(name,"ipo_stat")
        base = d.drop_duplicates("row_no").set_index("row_no")
        code = base.table_code.iloc[0]
        fields = MEASURES[code]
        values = d.pivot(index="row_no",columns="measure",values="amount")
        if len(d) != len(base)*len(fields) or set(values) != set(fields):
            raise ValueError("Incomplete IPO measures")
        result = (base[["profitability","sales_group"]].copy() if code=="t16b"
                  else pd.DataFrame({"year":base.cohort_year}))
        for field in fields:
            result[field] = values[field].astype(int if field.startswith("n_") or field=="pct_eps_negative" else float)
        return result.reset_index(drop=True)

    def energy(self):
        d = self.rows("owid_energy","energy").rename(columns={"calendar_year":"year"})
        return d[["country","year","solar_electricity","solar_share_elec"]].astype(
            {"solar_electricity":float,"solar_share_elec":float})


@lru_cache(None)
def _pinned(snapshot):
    return MarketReader(snapshot)


def current():
    return _pinned(os.environ.get("THIEL_SQL_SNAPSHOT"))
