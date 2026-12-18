"""Write the cleaned SEC panels the notebooks analyse to output/panels/ (spec section 6.1, step 7).

    python panels.py               # from a sealed SQL Server SEC snapshot
    THIEL_SYNTHETIC=1 python panels.py   # testing only; the release gate refuses the result

The notebooks build these panels in memory from a pinned SQL snapshot. Writing them
out lets the assistant's re-analysis recipes (rag/analysis/) start from the same cleaned data the
notebooks used: thiel_common's own builders, so the scale fixes, exchange-traded-product filter and
successor links are part of every panel. Each recipe is tested to reproduce its notebook's
published numbers from these files.

Files are gzip CSV with a zeroed gzip timestamp, so an unchanged panel rewrites byte for byte.
`manifest.json` records each file's SHA-256, its row count, and whether the run was synthetic.
"""
from __future__ import annotations

import gzip
import hashlib
import io
import json
from datetime import datetime, timezone

import pandas as pd

import thiel_common as tc

YEARS = range(2011, 2026)
DIR = tc.OUT / "panels"


def build(dependencies=None) -> dict[str, pd.DataFrame]:
    if dependencies is not None:
        from research_data.sec_reader import current
        reader = current()
        reader.used.clear()

    def record(name):
        if dependencies is not None:
            dependencies[name] = sorted(reader.used)
            reader.used.clear()

    floats = tc.public_float_panel(YEARS)[["cik", "entityName", "year", "end", "val"]]
    floats = floats.assign(end=floats["end"].dt.strftime("%Y-%m-%d"))
    record("float_panel")

    fin = tc.annual_financials(YEARS)          # as filed: CIKs not yet linked to successors
    for c in ["revenue", "op_income", "net_income", "assets"]:
        fin[c] = pd.to_numeric(fin[c], errors="coerce").astype(float)
    fin = fin[["cik", "entityName", "year", "revenue", "op_income", "net_income", "assets"]]
    record("financials")

    sic = tc.sec_sic().rename("sic").rename_axis("cik").reset_index()
    record("sic_codes")

    sm = tc.annual_tag("SellingAndMarketingExpense", YEARS, "sm")
    rd = tc.annual_tag("ResearchAndDevelopmentExpense", YEARS, "rd")
    tags = sm.merge(rd, on=["cik", "year"], how="outer")
    record("expense_tags")

    # rows stay in the order the builders return them: the notebooks break ties (rank(method="first"),
    # unstable sorts) by row order, so a re-sorted panel could pick a different leader
    panels = {"float_panel": floats, "financials": fin, "sic_codes": sic, "expense_tags": tags}
    return {name: df.reset_index(drop=True) for name, df in panels.items()}


def write(panels: dict[str, pd.DataFrame], directory=DIR) -> dict:
    directory.mkdir(parents=True, exist_ok=True)
    files = {}
    for name, df in panels.items():
        text = df.to_csv(index=False, lineterminator="\n").encode("utf-8")
        buf = io.BytesIO()
        with gzip.GzipFile(filename="", mode="wb", fileobj=buf, mtime=0, compresslevel=9) as z:
            z.write(text)
        path = directory / f"{name}.csv.gz"
        path.write_bytes(buf.getvalue())
        files[path.name] = {"sha256": hashlib.sha256(buf.getvalue()).hexdigest(), "rows": len(df),
                            "columns": list(df.columns)}
    manifest = {"years": [YEARS.start, YEARS.stop - 1], "synthetic": tc.SYNTHETIC,
                "written_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "files": files}
    (directory / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    return manifest


if __name__ == "__main__":
    m = write(build())
    for f, info in m["files"].items():
        print(f"{f}: {info['rows']:,} rows")
    print("synthetic" if m["synthetic"] else "live data")
