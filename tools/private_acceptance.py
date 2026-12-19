"""Validate an isolated SQL rebuild and create an offline-only staging candidate."""
import argparse
from dataclasses import replace
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def validate(work, baseline, snapshot, dest):
    if dest.exists() or dest == ROOT / "build":
        raise ValueError("Supply a new, private drill directory")
    for script, *args in (("verify_analysis", baseline, work), ("verify_rebuild", work, str(snapshot)),
                          ("capture_lineage", work)):
        subprocess.run([sys.executable, ROOT / "tools" / (script + ".py"), *args], cwd=ROOT, check=True)
    sys.path.insert(0, str(ROOT))
    from tools.verify_lineage import LocalIndex, candidate
    from rag.config import load_settings
    from rag.ingest.run import ingest_notes, ingest_notebooks, ingest_registry, ingest_tables
    dest.mkdir(parents=True)
    settings = replace(load_settings(environ={}, dotenv={}), build_dir=dest, embedding_model=LocalIndex.model)
    ingest_notes(settings)
    for step in (ingest_notebooks, ingest_registry, ingest_tables):
        step(settings, work)
    rel = candidate(settings, work)
    verify_answers(settings, rel, snapshot)


def verify_answers(settings, rel, snapshot):
    from tools.verify_lineage import compare_sql, exercise
    dest = settings.build_dir
    evidence = exercise(settings, rel)
    checks = compare_sql(rel, evidence)
    if checks["snapshot"] != snapshot:
        raise ValueError("Unexpected snapshot")
    report = dict(release=rel.release_id, traces=evidence, sql=checks)
    (dest / "acceptance.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(rel.release_id, checks)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("work", type=Path)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("snapshot", type=int)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    validate(args.work.resolve(), args.baseline.resolve(), args.snapshot, args.dest.resolve())
