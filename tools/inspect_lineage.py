"""Inspect one verified release or audit record. Optionally export a read-only SSMS query."""
import argparse
from dataclasses import replace
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from rag.agent.audit import AuditLog
from rag.config import load_settings
from rag.lineage import identity
from rag.release import open_release


def sql_text(release, artifact=None, job=None):
    def literal(value):
        return "NULL" if value is None else "N'" + value.replace("'", "''") + "'"
    data = json.dumps(release.lineage, separators=(",", ":"))
    variables = {"lineage": data, "release": release.release_id, "artifact": artifact, "job": job}
    declarations = "".join(f"DECLARE @{name} nvarchar(max) = {literal(value)};\n"
                           for name, value in variables.items())
    return declarations + (ROOT / "research_data/sql/inspect_lineage.sql").read_text(encoding="utf8")


def inspect(settings, release_id, record_id=None):
    record = None
    if record_id:
        audit = AuditLog(settings.audit_dir)
        if audit.verify():
            raise ValueError("Damaged audit chain")
        record = audit.find(record_id)
        if not record or (release_id and record["release_id"] != release_id):
            raise ValueError("Record unavailable for this release")
        release_id = record["release_id"]
    release = open_release(settings, release_id)
    result = dict(release=identity(release.manifest), lineage="unavailable")
    if record and record["release_digest"] != release.manifest["content_digest"]:
        raise ValueError("Audit release mismatch")
    if release.lineage:
        data = release.lineage
        result.update(lineage="available", revision=data["revision"], jobs={k: len(v) for k, v in data["jobs"].items()})
        if record:
            if record["lineage"]["release"] != result["release"]:
                raise ValueError("Audit lineage mismatch")
            result["citations"] = record.get("cited_sources", [])
            result["evidence"] = record["lineage"]["evidence"]
            ids = {i for ref in result["evidence"].values() for i in ref.get("input_ids", [])}
            result["inputs"] = {i: data["snapshot"]["inputs"][i] for i in sorted(ids)}
            result["artifacts"] = {a: data["artifacts"][a] for ref in result["evidence"].values()
                                   for a in ref.get("artifacts", [])}
    return release, result


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--build", type=Path)
    cli.add_argument("--release")
    cli.add_argument("--record")
    cli.add_argument("--sql", type=Path)
    cli.add_argument("--artifact")
    cli.add_argument("--job")
    args = cli.parse_args()
    settings = load_settings()
    if args.build:
        settings = replace(settings, build_dir=args.build, audit_dir=args.build / "audit")
    release, result = inspect(settings, args.release, args.record)
    print(json.dumps(result, indent=2))
    if args.sql:
        if not release.lineage:
            cli.error("No historical SQL lineage available")
        with args.sql.open("x", encoding="utf8") as f:
            f.write(sql_text(release, args.artifact, args.job))
