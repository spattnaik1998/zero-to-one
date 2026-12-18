"""Retained H1/H2/H4/H5 sources. No provider credentials or network calls."""
import csv
from dataclasses import asdict
from decimal import Decimal, InvalidOperation
import hashlib
import io
import json
from pathlib import Path

from .database import connect
from .importer import Source, Request, load
from .validator import Invalid, validate

ROOT = Path(__file__).resolve().parents[1]
PROVIDERS = {"yc_company": "YC", "energy": "OWID", "ipo_stat": "Ritter",
             "census_cell": "Census", "price": "Yahoo"}
ASM = ("RCPTOT", "VALADD", "PAYANN", "CSTMTOT")
CONC = ("VAL_PCT", "HHI", "RCPTOT", "FIRM")


def census(row, name):
    benchmark = name == "benchmark2022"
    edition = 2017 if benchmark else int(name[-4:])
    code = f"NAICS{edition}"
    for variable in ASM if benchmark else CONC:
        token = row[variable]
        try:
            number = Decimal(token)
            if not number.is_finite():
                raise Invalid("invalid_number")
            amount, flag = token, None
        except InvalidOperation:
            amount, flag = None, token or "blank"
        yield dict(survey_year=int(row["YEAR"]) if benchmark else edition,
                   geography=row["us"], naics_edition=edition, industry_code=row[code],
                   industry_label=row.get(code+"_LABEL"), concentration_code=row.get("CONCENFI"),
                   concentration_label=row.get("CONCENFI_LABEL"), variable=variable,
                   value_token=token, amount=amount, suppression_code=flag)


def parse(target, name, payload):
    if target == "yc_company":
        for r in json.loads(payload):
            yield dict(yc_id=r["id"], company_name=r["name"], batch=r["batch"],
                       team_size=r["team_size"], top_company=r["top_company"],
                       company_status=r["status"], industry=r["industry"], launched_epoch=r["launched_at"])
        return
    lines = io.StringIO(payload.decode("utf-8-sig"), newline="")
    rows = csv.DictReader(line for line in lines if not line.startswith("#"))
    for r in rows:
        if None in r or None in r.values():
            raise Invalid("malformed_csv")
        if target == "census_cell":
            yield list(census(r, name))
        elif target == "energy":
            yield dict(country=r["country"], iso_code=r["iso_code"] or None,
                       calendar_year=int(r["year"]), solar_electricity=r["solar_electricity"] or None,
                       solar_share_elec=r["solar_share_elec"] or None)
        elif target == "price":
            provider, symbol, basis = name.split("_") if name != "delisted_prices" else (
                "reference", r["ticker"], "px")
            price = r.get("close", r.get("Close"))
            if Decimal(price) <= 0:
                raise Invalid("nonpositive_price")
            yield dict(symbol=symbol.upper(), traded_on=r.get("date", r.get("Date")),
                       price_basis="total_return" if basis == "tr" else "split_adjusted",
                       close_token=price, close_price=price, currency="USD", reference_note=r.get("source"))
        elif target == "ipo_stat":
            year = int(r.pop("year")) if "year" in r else None
            profit, sales = r.pop("profitability", None), r.pop("sales_group", None)
            yield [dict(table_code=name.split("_")[1], cohort_year=year, profitability=profit,
                        sales_group=sales, measure=k, amount=v or None,
                        unit="count" if k.startswith("n_") else "USD_billion" if k=="proceeds_bn" else "percent")
                   for k,v in r.items()]
        else:
            raise Invalid("unknown_target")


def source(record):
    path = ROOT / record["relative_path"]
    name = path.stem
    target = record["destination"].split(".")[1]
    provider = PROVIDERS[target]
    if name.startswith("stooq_"):
        provider = "Stooq"
    elif name == "delisted_prices":
        provider = "Delisted"

    def checked(payload):
        if hashlib.sha256(payload).hexdigest() != record["sha256"]:
            raise Invalid("source_changed")
        return parse(target, name, payload)

    return Source(provider, name, target, checked, "markets-v1", path,
                  media="application/json" if target=="yc_company" else "text/csv",
                  expected_rows=int(record["source_count"]))


def inventory():
    with (ROOT/"docs/stage22-inputs.csv").open(encoding="utf-8-sig") as f:
        sources = [source(r) for r in csv.DictReader(f)
                   if r["destination"] in {"raw."+t for t in PROVIDERS}]
    if len(sources) != 48 or len({s.name for s in sources}) != 48:
        raise Invalid("inventory_incomplete")
    return sources


KEYS = {"yc_company": ("yc_id",), "energy": ("country","calendar_year"),
        "price": ("symbol","traded_on","price_basis"),
        "ipo_stat": ("table_code","cohort_year","profitability","sales_group","measure"),
        "census_cell": ("survey_year","geography","naics_edition","industry_code","concentration_code","variable")}


def preflight(sources):
    seen = set()
    for s in sources:
        n = 0
        for n, record in enumerate(s.parser(s.path.read_bytes()), 1):
            for fact in record if isinstance(record,list) else [record]:
                row = validate(s.target, fact)
                key = (s.provider, *(row[k] for k in KEYS[s.target]))
                if key in seen:
                    raise Invalid("duplicate_"+s.target)
                seen.add(key)
        if n != s.expected_rows:
            raise Invalid("unexpected_count")
    return len(seen)


if __name__ == "__main__":
    inputs = inventory()
    print("Validated facts", preflight(inputs), flush=True)
    with connect() as db:
        db.timeout = 1200
        result = load(db, [Request(s, allow_empty=s.expected_rows==0) for s in inputs],
                      revision=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), batch_size=1200)
        print(json.dumps(asdict(result)))
