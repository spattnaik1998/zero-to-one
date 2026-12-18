"""Import the retained SEC frames and quarterly classification extracts."""
import csv
from dataclasses import asdict
from decimal import Decimal
import hashlib
import json
from pathlib import Path

from .database import connect
from .importer import Request, Source, csv_parser, load
from .validator import Invalid, validate

ROOT = Path(__file__).resolve().parents[1]


def parse_frame(name, payload):
    tax, tag, unit, frame = name.split("_")
    doc = json.loads(payload, parse_int=str, parse_float=str)
    rows = doc["data"]
    if rows and (doc["taxonomy"], doc["tag"], doc["uom"], doc["ccp"]) != (tax, tag, unit, frame):
        raise Invalid("frame_mismatch")
    if "pts" in doc and int(doc["pts"]) != len(rows):
        raise Invalid("frame_count")
    for r in rows:
        if not r["cik"].isdigit() or int(r["cik"]) <= 0:
            raise Invalid("issuer")
        yield dict(cik=int(r["cik"]), company_name=r["entityName"], accession=r["accn"],
                   taxonomy=tax, tag=tag, unit=unit, frame_code=frame, period_start=r.get("start"),
                   period_end=r["end"], location_code=r.get("loc"), value_token=r["val"], amount=r["val"])


def source(path, digest, expected):
    industry = path.suffix == ".csv"
    name = path.stem

    def classification(row):
        sic = row["sic"]
        if sic and (len(sic) != 4 or not sic.isdigit()):
            raise Invalid("sic")
        return dict(cik=int(row["cik"]), company_name=row["name"], filing_quarter=name[-6:], sic=sic or None)

    def parse(payload):
        if hashlib.sha256(payload).hexdigest() != digest:
            raise Invalid("source_changed")
        if industry:
            return csv_parser(["cik","name","sic"], classification)(payload)
        return parse_frame(name, payload)

    return Source("SEC", name, "sec_industry" if industry else "sec_fact", parse, "sec-v1",
                  path, media="text/csv" if industry else "application/json", expected_rows=expected)


def inventory():
    with (ROOT/"docs/stage22-inputs.csv").open(encoding="utf-8-sig") as f:
        sources = [source(ROOT/r["relative_path"], r["sha256"], int(r["source_count"]))
                   for r in csv.DictReader(f) if r["destination"] in {"raw.sec_fact","raw.sec_industry"}]
    if len({s.name for s in sources}) != 278 or sum(s.expected_rows for s in sources) != 750502:
        raise Invalid("inventory_incomplete")
    return sources


def preflight(sources):
    # A filing may appear in several frames. Check the whole batch before load()
    # can write anything. Compare numeric values independently of JSON spelling.
    facts = {}
    for s in sources:
        n = 0
        for n, raw in enumerate(s.parser(s.path.read_bytes()), 1):
            row = validate(s.target, raw)
            if s.target == "sec_fact":
                key = (row["cik"], row["accession"].rstrip(), row["period_start"],
                       row["period_end"], row["taxonomy"], row["tag"], row["unit"])
                amount = Decimal(row["amount"])
                if key in facts:
                    if facts[key] != amount:
                        raise Invalid("conflicting_sec_fact")
                    raise Invalid("duplicate_sec_fact")
                facts[key] = amount
        if n != s.expected_rows:
            raise Invalid("unexpected_count")


def migrate():
    sources = inventory()
    preflight(sources)
    print("All SEC files and rows validated", flush=True)
    with connect() as db:
        db.timeout = 1200
        revision = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        result = load(db, [Request(s,allow_empty=s.expected_rows == 0) for s in sources],
                      revision=revision, batch_size=1500)
    print(json.dumps(asdict(result)), flush=True)


if __name__ == "__main__":
    migrate()
