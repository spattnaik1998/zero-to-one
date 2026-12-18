"""Profile retained inputs locally without contacting data providers."""
import csv
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def profile(path):
    p = Path(path)
    group = p.parent.name
    if p.suffix == ".zip":
        with ZipFile(p) as z:
            assert z.testzip() is None
            return "ingest.asset", len(z.namelist()), "archive members"
    if p.suffix == ".xlsx":
        import openpyxl
        book = openpyxl.load_workbook(p, read_only=True)
        try:
            if group == "aioe":
                sheet = book["Appendix A"]
                return "raw.ai_exposure", sum(1 for _ in sheet.values)-1, "Appendix A"
            return "ingest.asset", len(book.sheetnames), "workbook sheets"
        finally:
            book.close()
    if p.suffix == ".json":
        data = json.loads(p.read_bytes())
        if group == "sec":
            rows = data["data"]
            return "raw.sec_fact", len(rows), "|".join(sorted(set().union(*(r.keys() for r in rows))))
        return "raw.yc_company", len(data), "|".join(sorted(data[0]))
    target = {"fred":"series_observation","bls":"series_observation","prices":"price",
              "sec":"sec_industry","census":"census_cell","raw":"energy",
              "reference":"ipo_stat","oews":"employment","onet":"occupation_score"}[group]
    if p.name == "delisted_prices.csv":
        target = "price"
    if p.name == "soc_2010_2018.csv":
        target = "soc_link"
    with p.open(encoding="utf-8-sig", newline="") as f:
        rows = csv.reader((s for s in f if not s.startswith("#")), delimiter="\t" if p.suffix==".txt" else ",")
        fields = next(rows)
        count = sum(1 for row in rows if row)
    return ("ingest.asset" if p.suffix == ".txt" else "raw."+target), count, "|".join(fields)


def main():
    docs = ROOT / "docs"
    with (docs/"retention-inputs.csv").open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == len({r["relative_path"] for r in rows}) == 370
    for r in rows:
        p = ROOT/r["relative_path"]
        if hashlib.sha256(p.read_bytes()).hexdigest() != r["sha256"]:
            raise ValueError(f"Input differs from retained baseline: {p.name}")
        r["destination"], r["source_count"], r["fields_or_count_unit"] = profile(p)
        r["bytes"] = p.stat().st_size
    with (docs/"stage22-inputs.csv").open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
