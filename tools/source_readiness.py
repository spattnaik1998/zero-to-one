"""Read-only deployment preflight. Report missing evidence without exporting owner identities."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def assess(snapshot, rows, now):
    expected = snapshot["inputs"]
    seen, reasons, deadlines, providers = set(), Counter(), [], {}
    for row in rows:
        key = str(row["requested_id"])
        if (key in seen or key not in expected or row["snapshot_id"] != snapshot["id"]
                or row["parse_id"] != expected[key]["parse_id"]):
            raise ValueError("Snapshot selection drift")
        seen.add(key)
        issues = []
        if (row["owner_name"] or "").strip().casefold() in ("", "pending", "unknown", "tbd", "unassigned"):
            issues.append("owner_pending")
        retrieved, due = row["retrieved_utc"], row["due_utc"]
        if row["freshness"] != "FRESH" or not retrieved or not due or not retrieved <= now < due:
            issues.append("freshness_pending")
        else:
            deadlines.append(due)
        if row["health_status"] not in ("HEALTHY", "EXPECTED_EMPTY"):
            issues.append("health_review")
        reasons.update(issues)
        providers.setdefault(row["provider"], Counter()).update(issues)
    if not seen or seen != set(expected):
        raise ValueError("Incomplete selection inventory")
    return dict(snapshot=snapshot["id"], selections=len(seen), blockers=dict(reasons),
                by_provider=providers, ready=not reasons,
                valid_until_utc=None if reasons else min(deadlines).replace(tzinfo=timezone.utc).isoformat())


def inspect_release(release):
    from research_data.database import connect
    snapshot = release.lineage["snapshot"]
    with connect() as db:
        if db.execute("SELECT snapshot_id FROM research.active_snapshot").fetchval() != snapshot["id"]:
            raise ValueError("Release does not use active snapshot")
        cur = db.execute("""SELECT snapshot_id, requested_id, parse_id, provider, owner_name,
            freshness, retrieved_utc, due_utc, health_status FROM research.data_health OPTION (MAXDOP 1)""")
        names = [d[0] for d in cur.description]
        rows = [dict(zip(names, row)) for row in cur]
        return assess(snapshot, rows, db.execute("SELECT SYSUTCDATETIME()").fetchval())


if __name__ == "__main__":
    from rag.config import load_settings
    from rag.release import open_release
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("release")
    args = parser.parse_args()
    settings = load_settings(environ={"RAG_BUILD_DIR": str(args.build.resolve())}, dotenv={})
    report = inspect_release(open_release(settings, args.release))
    print(json.dumps(report, indent=2))
    sys.exit(0 if report["ready"] else 1)
