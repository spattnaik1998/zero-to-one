"""Import the retained FRED and BLS files. No external requests are made."""
from collections import Counter
import csv
from dataclasses import asdict
from datetime import date
from decimal import Decimal
import hashlib
import json
from pathlib import Path

from .database import connect
from .importer import Source, Request, csv_parser, ingest
from .validator import Invalid

ROOT = Path(__file__).resolve().parents[1]
ANNUAL = {"RTFPNAUSA632NRUG", "SPDYNLE00INUSA"}
QUARTERLY = {"OPHNFB", "PNFI", "PRS85006173", "LES1252881600Q",
             "B009RC1Q027SBEA", "Y001RC1Q027SBEA", "Y033RC1Q027SBEA"}


def parser(series, provider, digest):
    frequency = "annual" if series in ANNUAL else "quarterly" if series in QUARTERLY else "monthly"
    adjustment = None
    if series.startswith("CUUR") or series == "CPIAUCNS":
        adjustment = "unadjusted"
    elif series.startswith("CUSR") or series in ("CPIAUCSL", "CPIMEDSL"):
        adjustment = "seasonally adjusted"

    def convert(row):
        token = row["value"]
        missing = token == ("." if provider == "FRED" else "-")
        return dict(series_id=series, observed_on=row["date"], frequency=frequency,
                    adjustment=adjustment, value_token=token,
                    amount=None if missing else token,
                    missing_reason="provider_missing" if missing else None)

    read = csv_parser(["date", "value"], convert)

    def parse(payload):
        if hashlib.sha256(payload).hexdigest() != digest:
            raise Invalid("source_changed")
        days = set()
        for row in read(payload):
            day = date.fromisoformat(row["observed_on"])
            if day in days:
                raise Invalid("duplicate_date")
            if day.day != 1 or (frequency == "annual" and day.month != 1) or (
                    frequency == "quarterly" and day.month not in (1, 4, 7, 10)):
                raise Invalid("unexpected_period")
            days.add(day)
            yield row
    return parse


def inventory(root=ROOT):
    with (root / "docs/stage22-inputs.csv").open(encoding="utf-8-sig") as f:
        rows = [r for r in csv.DictReader(f) if r["destination"] == "raw.series_observation"]
    sources = {}
    for row in rows:
        path = root / row["relative_path"]
        provider, series = path.parent.name.upper(), path.stem
        digest = row["sha256"]
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise Invalid("source_changed")
        sources[provider, series] = Source(
            provider, series, "series_observation", parser(series, provider, digest),
            "economic-v1", path, expected_rows=int(row["source_count"]))
    if len(rows) != 32 or Counter(p for p, _ in sources) != {"FRED": 28, "BLS": 4}:
        raise Invalid("inventory_incomplete")
    return sources


def plan(sources):
    """Request the CUUR series, preserving both failed FRED attempts before BLS."""
    used = set()
    requests = []
    for (provider, series), primary in sorted(sources.items()):
        if provider != "FRED" or series.startswith("CUSR"):
            continue
        used.add((provider, series))
        alternatives = ()
        if primary.expected_rows == 0:
            adjusted = ("FRED", "CUSR" + series[4:])
            bls = ("BLS", series)
            if not series.startswith("CUUR") or adjusted not in sources or bls not in sources:
                raise Invalid("missing_fallback")
            alternatives = (sources[adjusted], sources[bls])
            if alternatives[0].expected_rows or not alternatives[1].expected_rows:
                raise Invalid("unexpected_fallback")
            used.update((adjusted, bls))
        requests.append(Request(primary, alternatives))
    if used != set(sources):
        raise Invalid("unused_asset")
    return requests


def reconcile(db, result, sources):
    """Check persisted bytes, individual cells, exact decimals and snapshot resolution."""
    files = db.execute("""
        SELECT i.provider,i.logical_name,a.payload,p.parse_id,p.source_rows
        FROM ingest.acquisition q JOIN ingest.asset a ON q.asset_id=a.asset_id
        JOIN ingest.source_input i ON i.input_id=a.input_id
        JOIN ingest.parsed_asset p ON p.asset_id=a.asset_id
        WHERE q.run_id=? AND p.parser_version='economic-v1' AND p.encoding_name='utf-8'
    """, result.run_id).fetchall()
    if len(files) != len(sources) or {(r[0], r[1]) for r in files} != set(sources):
        raise RuntimeError("Asset coverage mismatch")
    counts = Counter()
    missing = Counter()
    parse_ids = {}
    for provider, series, payload, parse_id, n in files:
        source = sources[provider, series]
        if source.path.read_bytes() != payload or n != source.expected_rows:
            raise RuntimeError(f"Source drift: {series}")
        with source.path.open(encoding="utf-8-sig", newline="") as f:
            expected = list(csv.DictReader(f))
        rows = db.execute("""
            SELECT row_no,series_id,observed_on,value_token,amount,missing_reason
            FROM raw.series_observation WHERE parse_id=? ORDER BY row_no
        """, parse_id).fetchall()
        if len(rows) != len(expected):
            raise RuntimeError(f"Count mismatch: {series}")
        for pos, (row, original) in enumerate(zip(rows, expected), 1):
            token = original["value"]
            absent = token in (".", "-")
            if tuple(row) != (pos, series, date.fromisoformat(original["date"]), token,
                              None if absent else Decimal(token), "provider_missing" if absent else None):
                raise RuntimeError(f"Mismatch: {series} row {pos}")
            counts[provider] += 1
            missing[provider] += int(absent)
        if n:
            parse_ids[series] = (provider, parse_id, n)
    selected = db.execute("""
        SELECT logical_name,provider,parse_id,COUNT(*) FROM research.economic_indicator
        WHERE snapshot_id=? GROUP BY logical_name,provider,parse_id
    """, result.snapshot_id).fetchall()
    if sorted(map(tuple,selected)) != sorted((s,*v) for s,v in parse_ids.items()):
        raise RuntimeError("Incorrect series selection")
    return dict(**asdict(result), counts=dict(counts), missing=dict(missing), selections=len(selected),
                bls_fallbacks=sorted(k for k,v in parse_ids.items() if v[0]=="BLS"))


def migrate():
    sources = inventory()
    revision = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    result = ingest(plan(sources), revision=revision)
    with connect() as db:
        return reconcile(db, result, sources)


if __name__ == "__main__":
    print(json.dumps(migrate(), indent=2))
