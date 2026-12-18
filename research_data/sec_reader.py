"""SEC pandas adapters for a pinned SQL Server snapshot."""
from functools import lru_cache
import json
import os

import pandas as pd

from .database import connect


class SecReader:
    def __init__(self, snapshot_id=None):
        with connect() as db:
            if snapshot_id is None:
                snapshot_id = db.execute("SELECT MAX(snapshot_id) FROM research.sec_input").fetchval()
            if not snapshot_id or not str(snapshot_id).isdigit() or int(snapshot_id) <= 0:
                raise ValueError("A positive, sealed SEC snapshot ID is required")
            self.snapshot_id = int(snapshot_id)
            rows = db.execute("SELECT logical_name, requested_id, parse_id, source_rows "
                              "FROM research.sec_input WHERE snapshot_id=?", self.snapshot_id).fetchall()
            self.inputs = {r[0]: tuple(r[1:]) for r in rows}
            if not rows or len(self.inputs) != len(rows):
                raise LookupError(f"Missing or ambiguous SEC inventory for snapshot {snapshot_id}")
        self.used = set()

    def _rows(self, name, sql):
        if name not in self.inputs:
            raise LookupError(f"Missing SEC input {name} in snapshot {self.snapshot_id}")
        request, parsed, expected = self.inputs[name]
        with connect() as db:
            rows = db.execute(sql, self.snapshot_id, parsed).fetchall()
        if len(rows) != expected:
            raise ValueError(f"SEC row count mismatch for {name}")
        self.used.add(request)
        return rows

    def frame(self, tag, period, tax="us-gaap", unit="USD"):
        rows = self._rows(f"{tax}_{tag}_{unit}_{period}", """
            SELECT accession,cik,company_name,location_code,period_end,value_token
            FROM research.sec_frame WHERE snapshot_id=? AND parse_id=? ORDER BY row_no
        """)
        # Raw names are Unicode. Reproduce the retained Windows screening and
        # display semantics here only, including the Grayscale registered mark.
        records = [(acc, cik, name.encode("utf8").decode("cp1252") if name else name,
                    loc, end.isoformat(), json.loads(token))
                   for acc, cik, name, loc, end, token in rows]
        df = pd.DataFrame(records, columns=["accn","cik","entityName","loc","end","val"])
        df["end"] = pd.to_datetime(df["end"])
        return df

    def sic(self, quarters):
        parts = []
        for q in quarters:
            rows = self._rows(f"fsds_sub_{q}", """
                SELECT cik,company_name,sic FROM research.sec_classification
                WHERE snapshot_id=? AND parse_id=? ORDER BY row_no
            """)
            parts.append(pd.DataFrame.from_records(rows,columns=["cik","name","sic"]).assign(q=q))
        sub = pd.concat(parts).dropna(subset=["sic"])
        return sub.sort_values("q").groupby("cik").sic.last().str.zfill(4)


@lru_cache(maxsize=1)
def _pinned(snapshot):
    return SecReader(snapshot)


def current():
    return _pinned(os.environ.get("THIEL_SQL_SNAPSHOT"))
