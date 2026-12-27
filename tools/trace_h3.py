"""Reproduce the published H3 count. Optional private checks use a fixed, local query."""
import argparse
import csv
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
ARTIFACT = "tables/h3c_top20_2014.csv"
QUERY = "SELECT count(*) AS survivors FROM h3c_top20_2014 WHERE still_top20"
SOURCE = "query:" + hashlib.sha256(QUERY.encode()).hexdigest()[:12]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def published(output):
    with (output / ARTIFACT).open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    require(sorted(float(r["rank_2014"]) for r in rows) == list(range(1, 21)), "Invalid 2014 cohort")
    flags = [1 <= float(r["rank_2025"] or "inf") <= 20 for r in rows]
    require([str(f) for f in flags] == [r["still_top20"] for r in rows], "Rank and flag disagree")
    summary = json.loads((output / "h3_summary.json").read_bytes())
    require(summary["end_year"] == 2025 and summary["top20_2014_still"] == sum(flags) == 8,
            "Published H3 result changed")
    return sum(flags)


def check_call(record, result, count):
    from rag.agent.audit import result_digest

    require(record["ok"] and not record["flagged"] and record["answer"].strip() == f"{count} firms remained."
            and SOURCE in record["cited_sources"],
            "Expected a completed answer citing the H3 query")
    require(result["results"][0]["source_id"] == SOURCE and result["results"][0]["rows"] == [[count]],
            "Unexpected query result")
    require(any(c["ok"] and c["name"] == "query_table" and c["input"] == {"sql": QUERY}
                and SOURCE in c["source_ids"] and c["result_sha256"] == result_digest(result)
                for a in record["attempts"] for c in a["tool_calls"]), "Recorded query or digest mismatch")


def replay(build, audit, record_id, count):
    from rag.agent.audit import AuditLog
    from rag.config import load_settings
    from rag.lineage import evidence
    from rag.tools.toolset import Toolset
    from tools.inspect_lineage import inspect

    settings = replace(load_settings(environ={}, dotenv={}), build_dir=build, audit_dir=audit)
    record = AuditLog(audit).find(record_id)
    release, trace = inspect(settings, None, record_id)
    require(record and record == AuditLog(audit).find(record_id), "Record changed during verification")
    ref = evidence(release, SOURCE, QUERY)
    require(ref.get("artifacts") == [ARTIFACT] and ref["jobs"] == ["H3"] and ref["input_ids"]
            and trace["evidence"].get(SOURCE) == ref, "Unexpected citation lineage")
    require(hashlib.sha256((ROOT / "output" / ARTIFACT).read_bytes()).hexdigest()
            == trace["artifacts"][ARTIFACT]["sha256"], "Use the exact CSV bytes from the evaluated build")
    with TemporaryDirectory() as scratch:
        model = SimpleNamespace(model=release.manifest["models"]["embedding_model"])
        result = Toolset(release, model, scratch_dir=Path(scratch)).call("query_table", {"sql": QUERY})
    check_call(record, result, count)
    return release, ref


def verify_sql(release, ref):
    from research_data.database import connect
    from tools.inspect_lineage import sql_text

    with connect() as db:
        cursor = db.execute(sql_text(release, ARTIFACT, "H3"))
        while cursor.description is None:
            require(cursor.nextset(), "Missing snapshot result set")
        snapshot = cursor.fetchall()
        require(len(snapshot) == 1 and snapshot[0].snapshot_id == release.lineage["snapshot"]["id"]
                and snapshot[0].sealed_utc is not None and cursor.nextset(), "Missing sealed snapshot")
        rows = cursor.fetchall()
        require(sorted(str(r.requested_id) for r in rows) == sorted(ref["input_ids"])
                and all(r.verification == "MATCH" for r in rows), "SQL selection mismatch")
        return len(rows)


def recompute(release, ref):
    """Run in the dedicated CLI process, with legacy network and synthetic inputs disabled."""
    snapshot = release.lineage["snapshot"]["id"]
    os.environ.update(THIEL_SQL_SNAPSHOT=str(snapshot), THIEL_SEC_LEGACY="0",
                      THIEL_SYNTHETIC="0", THIEL_SKIP_ASSETS="0")
    import pandas as pd
    from research_data.sec_reader import current
    from research_analysis.hypotheses.h3_durability import survival
    import thiel_common as tc

    reader = current()
    require(reader.snapshot_id == snapshot and not reader.used and not tc.SYNTHETIC, "Need a fresh SQL reader")
    _, end, _, _, _, cohort, _ = survival(tc.public_float_panel(range(2011, 2026)))
    used = set(map(str, reader.used))
    require(end == 2025 and used and used.issubset(ref["input_ids"]), "Unexpected H3 inputs")
    pd.testing.assert_frame_equal(cohort.reset_index(drop=True), pd.read_csv(ROOT / "output" / ARTIFACT),
                                  check_exact=True)
    return len(used)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path)
    parser.add_argument("--audit", type=Path)
    parser.add_argument("--record")
    parser.add_argument("--sql", action="store_true", help="Verify revisions and rebuild the cohort on local SQL Server")
    args = parser.parse_args()
    if any((args.build, args.audit, args.record, args.sql)) and not all((args.build, args.audit, args.record)):
        parser.error("Private verification requires --build, --audit and --record together")
    count = published(ROOT / "output")
    report = {"survivors": count, "cohort": 20, "audit_verified": False, "sql_matches": None}
    if args.record:
        release, ref = replay(args.build, args.audit, args.record, count)
        report.update(audit_verified=True, snapshot=release.lineage["snapshot"]["id"],
                      job_inputs=len(ref["input_ids"]))
        if args.sql:
            report["sql_matches"] = verify_sql(release, ref)
            report["cohort_inputs"] = recompute(release, ref)
    print(json.dumps(report))


if __name__ == "__main__":
    main()
