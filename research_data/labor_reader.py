"""Read H8 inputs from a single sealed snapshot."""
from functools import lru_cache
import io
import os

import pandas as pd

from .database import connect
from .economic_reader import EconomicReader


class LaborReader:
    def __init__(self, snapshot=None):
        with connect() as db:
            if snapshot is None:
                snapshot = db.execute("SELECT MAX(snapshot_id) FROM research.labor_input").fetchval()
            if not snapshot or not str(snapshot).isdigit():
                raise ValueError("Expected a sealed labor snapshot")
            self.snapshot_id = int(snapshot)
            rows = db.execute("SELECT logical_name, destination, parse_id, source_rows "
                              "FROM research.labor_input WHERE snapshot_id=?",self.snapshot_id).fetchall()
        self.inputs = {r[0]:tuple(r[1:]) for r in rows}
        if not rows or len(rows)!=len(self.inputs):
            raise LookupError("Missing or ambiguous labor inventory")
        self.economy = EconomicReader(self.snapshot_id)
        self.used = set()

    def rows(self,name,target):
        if target not in {"employment","occupation_score","ai_exposure","soc_link"} or (
                name not in self.inputs or self.inputs[name][0]!=target):
            raise LookupError(f"Missing {name} in snapshot {self.snapshot_id}")
        _,parsed,count = self.inputs[name]
        with connect() as db:
            cur = db.execute(f"SELECT * FROM research.{target} WHERE snapshot_id=? AND parse_id=? "
                             "ORDER BY row_no",self.snapshot_id,parsed)
            d = pd.DataFrame.from_records(cur.fetchall(),columns=[col[0] for col in cur.description])
        width = 3 if target=="occupation_score" else 1
        if not count or d.row_no.tolist()!=[i for i in range(1,count+1) for _ in range(width)]:
            raise ValueError(f"Incomplete {name}")
        self.used.add(name)
        return d

    def latest(self,candidates):
        for year in candidates:
            if f"national_{year}" in self.inputs:
                return year
        raise LookupError("No requested OEWS survey in snapshot")

    def employment(self,year):
        d = self.rows(f"national_{year}","employment")
        if not d.survey_year.eq(year).all() or not d.soc_edition.eq(2010 if year==2014 else 2018).all():
            raise ValueError("Mismatched OEWS edition")
        return pd.DataFrame(dict(occ_code=d.soc,title=d.title,emp=d.employment,wage=d.annual_wage.astype(float)))

    def crosswalk(self):
        return self.rows("soc_2010_2018","soc_link")[["soc2010","soc2018"]]

    def onet(self):
        d = self.rows("onet_scores","occupation_score")
        values = d.pivot(index="row_no",columns="dimension",values="score")
        if set(values)!={"automation","computer","repetitive"} or values.isna().any().any():
            raise ValueError("Incomplete O*NET dimensions")
        values.index = pd.Index(d.soc.iloc[::3],name="soc")
        # Restore pandas' original CSV decimal conversion, including tied scores.
        return pd.read_csv(io.StringIO(values.map(lambda v: str(v.normalize())).to_csv()),index_col="soc")

    def exposure(self):
        d = self.rows("AIOE_DataAppendix","ai_exposure")
        return pd.Series(d.score.astype(float).values,index=pd.Index(d.soc,name="SOC Code"),name="AIOE")


@lru_cache(maxsize=1)
def _pinned(snapshot):
    return LaborReader(snapshot)


def current():
    return _pinned(os.environ.get("THIEL_SQL_SNAPSHOT"))
