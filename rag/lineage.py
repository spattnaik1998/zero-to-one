"""Portable research evidence. Serving does not import SQL drivers."""
import hashlib
import json
import platform
import re
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from .config import ROOT
from .sources import sha256

PANELS = {
    "h1_wealth_creation": ["float_panel"], "h1_tail": ["float_panel"],
    "h2_share_margin": ["financials", "sic_codes"], "h2_industry_margin": ["financials", "sic_codes"],
    "h3_decile_persistence": ["financials", "sic_codes"], "h3_top_survival": ["float_panel"],
    "h7_intensity": ["financials", "sic_codes", "expense_tags"],
    "h7_growth": ["financials", "sic_codes", "expense_tags"],
}


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def environment():
    packages = {}
    for name in ("numpy pandas scipy powerlaw matplotlib pyodbc duckdb rank-bm25 nbformat "
                 "jupyter-client nbclient ipykernel anthropic openai pdfplumber").split():
        try:
            packages[name] = version(name)
        except PackageNotFoundError:
            packages[name] = None
    return {"python": platform.python_version(), "packages": packages}


def code(root=ROOT):
    files = {}
    for pattern in ("research_analysis/**/*.py", "research_data/*.py", "research_data/sql/migrations/*.sql",
                    "notebooks/0*.ipynb", "thiel_common.py", "panels.py", "findings_report.py",
                    "tools/sql_rebuild.py", "tools/capture_lineage.py", "rag/**/*.py"):
        for path in root.glob(pattern):
            content = path.read_bytes()
            if path.suffix == ".ipynb":
                content = json.dumps([(c["cell_type"], "".join(c["source"]))
                                      for c in json.loads(content)["cells"]]).encode()
            files[path.relative_to(root).as_posix()] = hashlib.sha256(content.replace(b"\r\n", b"\n")).hexdigest()
    return files


def validate(data):
    if data.get("version") != 2 or data.get("build_id") != digest({k: v for k, v in data.items() if k != "build_id"}):
        raise ValueError("Invalid lineage version or build fingerprint")
    snapshot = data["snapshot"]
    inputs = snapshot["inputs"]
    if not inputs or data["snapshot_digest"] != digest(snapshot) or not snapshot["id"]:
        raise ValueError("Invalid input snapshot")
    jobs = data["jobs"]
    expected = {f"H{n}" for n in range(1, 9)} | {p for names in PANELS.values() for p in names}
    if set(jobs) != expected or any(not ids or set(ids) - inputs.keys() for ids in jobs.values()):
        raise ValueError("Missing or unknown job dependencies")
    artifacts = data["artifacts"]
    if not artifacts or any(not a["producer"] or not a["jobs"] or set(a["jobs"]) - jobs.keys()
                            for a in artifacts.values()):
        raise ValueError("Unresolved artifact producer")
    if data["recipes"] != PANELS or not data["code"] or not data["environment"]:
        raise ValueError("Incomplete analytical identity")


def verify_inputs(root, data):
    validate(data)
    files = {p.relative_to(root / "output").as_posix(): sha256(p)
             for p in (root / "output").rglob("*") if p.is_file() and p.name != "provenance.json"}
    if files != {k: v["sha256"] for k, v in data["artifacts"].items()}:
        raise ValueError("Research outputs differ from recorded build")
    if data["code"] != code() or data["environment"] != environment():
        raise ValueError("Research code or environment changed")
    for name, expected in data["traces"].items():
        if sha256(root / name) != expected:
            raise ValueError("Source trace modified")
    if sha256(root / "validation.json") != data["validation"]:
        raise ValueError("Validation evidence modified")
    for name, value in code(root).items():
        if data["code"].get(name) != value:
            raise ValueError(f"Research source differs from recorded code: {name}")


def identity(manifest):
    return {k: manifest[k] for k in ("release_id", "content_digest", "models", "lineage_version",
                                     "build_id", "snapshot_id", "snapshot_digest")
            if k in manifest}


def evidence(release, source, sql=""):
    """Resolve citations at artifact/job granularity, without asserting row-level causality."""
    data = getattr(release, "lineage", None)
    if not data:
        return {"status": "legacy-unavailable"}
    names = []
    if source.startswith("run:"):
        names = ["panels/" + p + ".csv.gz" for p in data["recipes"][source.split(":")[1]]]
    elif source.startswith("summary:"):
        names = [source.split(":")[1].lower() + "_summary.json"]
    elif source.startswith("table:"):
        names = ["tables/" + source[6:] + ".csv"]
    elif source.startswith("figure:"):
        names = ["figures/" + source[7:] + ".png"]
    elif source.startswith("query:"):
        names = [k for k in data["artifacts"] if k.startswith("tables/") and
                 re.search(r"\b" + re.escape(Path(k).stem) + r"\b", sql, re.I)]
        if re.search(r"\bsummary_values\b", sql, re.I):
            names += [k for k in data["artifacts"] if k.endswith("_summary.json")]
    else:
        kind = source.split(":")[0]
        file = {"claim": "claims_registry.json", "quote": "claims_registry.json",
                "chapter": "chapter_map.json"}.get(kind)
        if source.startswith("nb-"):
            file = "notebook_chunks.jsonl"
        elif source.startswith("note"):
            file = "notes_chunks.jsonl"
        if file:
            return {"status": "release", "file": file, "sha256": release.manifest["files"][file]["sha256"]}
    if not names or set(names) - data["artifacts"].keys():
        return {"status": "unresolved"}
    jobs = sorted({j for name in names for j in data["artifacts"][name]["jobs"]})
    return {"status": "job", "artifacts": names, "jobs": jobs,
            "input_ids": sorted({i for j in jobs for i in data["jobs"][j]})}
