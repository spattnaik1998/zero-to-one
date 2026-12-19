"""Attach SQL evidence to an isolated verified research build, never to CURRENT."""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from rag import lineage
from rag.sources import git_state, sha256
from research_data.database import connect

SELECTIONS = """
SELECT s.requested_id,i.provider,i.logical_name,s.resolution,p.parse_id,p.parser_version,
 p.source_rows,p.destination,p.asset_id,a.content_hash,p.normalized_hash,
 src.provider,src.logical_name,HASHBYTES('SHA2_256',a.payload)
FROM ingest.selection s JOIN ingest.source_input i ON i.input_id=s.requested_id
JOIN ingest.parsed_asset p ON p.parse_id=s.parse_id
JOIN ingest.asset a ON a.asset_id=p.asset_id
JOIN ingest.source_input src ON src.input_id=a.input_id
WHERE s.snapshot_id=? ORDER BY s.requested_id
"""


def inventory(snapshot):
    import pyodbc
    with connect() as db:
        db.timeout = 300
        if db.execute("SELECT snapshot_id FROM research.active_snapshot").fetchval() != snapshot:
            raise ValueError("Build does not use the approved snapshot")
        inputs = {}
        for key, provider, name, resolution, parsed, parser, rows, target, asset, raw, norm, src, label, actual in db.execute(SELECTIONS, snapshot):
            if raw != actual:
                raise ValueError(f"Payload hash mismatch {key}")
            inputs[str(key)] = dict(provider=provider, name=name, resolution=resolution, parse_id=parsed,
                                    parser=parser, rows=rows, destination=target, asset_id=asset,
                                    sha256=raw.hex(), normalized=norm.hex(), source_provider=src, source_name=label)
        return dict(id=snapshot, inputs=inputs, driver=db.getinfo(pyodbc.SQL_DRIVER_VER),
                    schema=db.execute("SELECT MAX(version) FROM dbo.schema_migrations").fetchval())


def capture(work):
    import shutil
    if not (work / "README.md").exists():
        shutil.copyfile(ROOT / "README.md", work / "README.md")
    validation = json.loads((work / "validation.json").read_bytes())
    if validation["errors"]:
        raise ValueError("Unverified research build")
    snapshot = validation["snapshot"]
    os.environ["THIEL_SQL_SNAPSHOT"] = str(snapshot)
    import panels
    selected = inventory(snapshot)
    records = selected["inputs"]
    jobs = {}
    traces = {}
    for file in sorted(work.glob("*.trace.json")):
        trace = json.loads(file.read_bytes())
        if trace["snapshot"] != snapshot or trace["violations"]:
            raise ValueError(file.name)
        traces[file.name] = sha256(file)
        if file.name.startswith(("panels.", "findings_report.")):
            continue
        ids = set()
        for category, entries in trace["inputs"].items():
            for name in entries:
                matches = [k for k, r in records.items() if
                           (r["parse_id"] == entries[name]["parse_id"] if category == "economic"
                            else r["name"] == name)]
                if len(matches) != 1:
                    raise ValueError((file.name, name, matches))
                ids.update(matches)
        jobs[file.stem.split("_")[1]] = sorted(ids)
    if len(traces) != 10:
        raise ValueError("Incomplete input traces")
    deps = {}
    with tempfile.TemporaryDirectory() as tmp:
        manifest = panels.write(panels.build(deps), Path(tmp))
        for name, meta in manifest["files"].items():
            if sha256(work / "output/panels" / name) != meta["sha256"]:
                raise ValueError("Panel replay failed " + name)
            job = name.split(".")[0]
            jobs[job] = sorted(map(str, deps[job]))
    used = {records[k]["name"] for group in deps for k in jobs[group]}
    if used != set(json.loads((work / "panels.trace.json").read_bytes())["inputs"]["SEC"]):
        raise ValueError("Panel dependency trace mismatch")
    artifacts = {}
    for name, meta in validation["artifacts"].items():
        base = Path(name).name
        if name.startswith("panels/"):
            producer = "panels.py"
            parents = sorted(deps) if base == "manifest.json" else [base.split(".")[0]]
        elif re.match(r"h[1-8]", base):
            parents = [base[:2].upper()]
            folder = "presentation" if name.startswith("figures/") else "hypotheses"
            producer = next((work / "research_analysis" / folder).glob(base[:2] + "_*.py")).relative_to(work).as_posix()
        elif name == "Zero_to_One_Findings.pdf":
            producer = "findings_report.py"
            parents = [f"H{i}" for i in range(1, 9)]
        else:
            raise ValueError(name)
        artifacts[name] = dict(sha256=meta["sha256"], producer=producer, jobs=parents)
    data = dict(version=2, snapshot=selected, snapshot_digest=lineage.digest(selected),
                code=lineage.code(), environment=lineage.environment(), jobs=jobs, artifacts=artifacts,
                recipes=lineage.PANELS, traces=traces, validation=sha256(work / "validation.json"),
                revision=git_state()["commit"], seeds={"H1": 2014, "PYTHONHASHSEED": 0})
    data["build_id"] = lineage.digest(data)
    lineage.verify_inputs(work, data)
    path = work / "lineage.json"
    path.write_text(json.dumps(data, sort_keys=True, indent=2), encoding="utf-8")
    print(data["build_id"], len(records), len(artifacts), {k: len(v) for k, v in jobs.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("work", type=Path)
    capture(parser.parse_args().work)
