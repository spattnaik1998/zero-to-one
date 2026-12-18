"""Read economic evidence from a single sealed SQL Server snapshot."""
import os

import pandas as pd

from .database import connect


class EconomicReader:
    def __init__(self, snapshot_id=None):
        if snapshot_id is None:
            snapshot_id = os.environ.get("THIEL_SQL_SNAPSHOT")
        with connect() as db:
            if snapshot_id is None:
                snapshot_id = db.execute(
                    "SELECT MAX(snapshot_id) FROM research.economic_indicator"
                ).fetchval()
            if not snapshot_id or not str(snapshot_id).isdigit() or int(snapshot_id) < 1:
                raise ValueError("A positive, sealed economic snapshot ID is required")
            self.snapshot_id = int(snapshot_id)
            rows = db.execute("""
                SELECT logical_name, provider, series_id, parse_id, observed_on, value_token,
                       amount, missing_reason
                FROM research.economic_indicator
                WHERE snapshot_id=? ORDER BY logical_name, observed_on
            """, self.snapshot_id).fetchall()
            self._values, self.sources = read_series(rows)
        if not self.sources:
            raise LookupError(f"No economic data for snapshot {self.snapshot_id}")
        self.requested = set()

    def series(self, name):
        if name not in self._values or self._values[name].empty:
            raise LookupError(f"Missing required series {name} in snapshot {self.snapshot_id}")
        self.requested.add(name)
        return self._values[name].copy()


def read_series(rows):
    from decimal import Decimal

    values, sources = {}, {}
    for name, provider, actual, parse_id, day, token, amount, reason in rows:
        origin = dict(provider=provider, series=actual, parse_id=parse_id)
        if sources.setdefault(name, origin) != origin:
            raise ValueError(f"Ambiguous series {name}")
        dates, tokens = values.setdefault(name, ([], []))
        if amount is None and reason:
            continue
        if reason or amount is None or Decimal(token) != amount:
            raise ValueError(f"Inconsistent observation for {name} on {day}")
        dates.append(day)
        tokens.append(token)
    result = {}
    for name, (dates, tokens) in values.items():
        index = pd.DatetimeIndex(dates, name="date")
        if not index.is_unique:
            raise ValueError(f"Duplicate dates in {name}")
        # Preserve pandas' historical decimal-to-float conversion for notebook parity.
        result[name] = pd.Series(pd.to_numeric(tokens), index=index, name=name).sort_index()
    return result, sources
