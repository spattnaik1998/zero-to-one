"""Private offline acceptance drill. Never change CURRENT or invoke a model provider."""
import argparse
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import re
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(1, str(ROOT / "tests"))

from chat_support import ScriptedClaude, call, reply, said
from rag import lineage, release
from rag.agent.audit import AuditLog, ask_audited, result_digest
from rag.agent.orchestrator import Session
from rag.config import load_settings
from rag.ingest.index import build_indexes
from rag.tools.toolset import Toolset


class LocalIndex:
    """Deterministic word vectors for an explicitly non-promotable test release."""
    model = "offline-words-v1"

    def embed(self, texts):
        vectors = np.zeros((len(texts), 4096), dtype=np.float32)
        for row, text in zip(vectors, texts):
            for token in re.findall(r"\w+", text.lower()):
                row[int(hashlib.sha256(token.encode()).hexdigest()[:8], 16) % len(row)] += 1
            row /= np.linalg.norm(row)
        return vectors


def candidate(settings, work):
    inputs = settings.build_dir / "candidates"
    data = json.loads((work / "lineage.json").read_bytes())
    lineage.verify_inputs(work, data)
    report = release.GateReport()
    report.add("offline lineage drill", True, data["build_id"])
    build_indexes(inputs, inputs / "indexes.duckdb", LocalIndex())
    for check in (release.check_provenance(work), release.check_panels(work),
                  release.check_candidates_current(work, inputs, settings),
                  release.check_database(work, inputs), release.check_index(inputs, settings)):
        print(check, flush=True)
        report.checks.append(check)
    report.verified_digest = release.candidate_digest(work, inputs)
    entry = release.publish(settings, report, root=work)
    return release.open_release(settings, entry["release_id"])


def exercise(settings, rel):
    audit = AuditLog(settings.build_dir / "audit")
    tools = Toolset(rel, LocalIndex())
    for hyp, query, expected in (
        ("H6", "Labour productivity growth by period", "table:h6a_productivity_growth"),
        ("H2", "Airlines big tech operating margins", "table:h2c_airlines_vs_bigtech"),
    ):
        hits = tools.call("find_data", dict(query=query, hypothesis=hyp, type="table", k=5))["results"]
        if not hits or hits[0]["source_id"] != expected:
            raise ValueError(f"Unexpected top result for {hyp}")
    sql = ("SELECT period, growth_pct_per_year FROM h6a_productivity_growth "
           "WHERE measure LIKE 'Labour%' AND start >= 2004 ORDER BY start")
    query_id = "query:" + hashlib.sha256(sql.encode()).hexdigest()[:12]
    cases = [
        ("Compare US nonfarm labour productivity growth before and after 2014.",
         "query_table", {"sql": sql}, query_id,
         "US nonfarm labour productivity grew 1.576% per year in 2004-2014 and 1.868% in 2014-2025."),
        ("What is the published H2 conclusion?", "get_claim", {"id": "H2"}, "claim:H2",
         "H2 partly holds."),
    ]
    from rag.analysis import recipes
    for params in ({"sic_codes": ["4512"]}, {"sic_codes": ["4512"], "first_year": 2015, "last_year": 2024}):
        recipe = "h2_industry_margin"
        used = recipes.check_params(recipes.RECIPES[recipe], params)
        rid = tools.run_id(rel.release_id, recipe, used)
        result = tools.call("run_analysis", {"recipe": recipe, **params})["results"][1]
        table = result["table"] if "table" in result else result
        row = table["rows"][-1]
        if isinstance(row, list):
            row = dict(zip(table["columns"], row))
        print("SEC", row, flush=True)
        cases.append((f"Recalculate airline margins through {row['year']}.", "run_analysis",
                      {"recipe": recipe, **params}, f"run:{recipe}:{rid}",
                      f"In a new analysis of scheduled airlines, aggregate operating margin was "
                      f"{row['op_margin_pct']:.1f}% in {row['year']}."))
    traces = []
    for question, name, args, source, answer in cases:
        script = [reply(call("step", name, **args), stop="tool_use"), reply(said(answer, source))]
        session = Session(tools, ScriptedClaude({question: script}), "claude-opus-5-5")
        checked, record = ask_audited(session, question, audit, user="drill")
        if checked.flagged or not checked.verification.passed or not checked.answer.ok:
            raise ValueError(checked.verification.to_dict())
        logged = record["attempts"][0]["tool_calls"][0]
        if logged["result_sha256"] != result_digest(tools.call(name, args)):
            raise ValueError("Evidence replay mismatch")
        refs = record["lineage"]["evidence"][source]
        if refs["status"] not in ("job", "release"):
            raise ValueError("Unmapped citation")
        traces.append(dict(record=record["record_id"], source=source, answer=answer, lineage=refs))
    if audit.verify():
        raise ValueError("Audit failed")
    return traces


def compare_sql(rel, traces):
    """Independently check the snapshot, all job links and the four numerical values."""
    from tools.inspect_lineage import sql_text
    from research_data.database import connect
    from research_data.economic_reader import EconomicReader
    from rag.analysis.recipes import Panels

    snapshot = rel.lineage["snapshot"]["id"]
    expected = sum(len(rel.lineage["jobs"][j]) for artifact in rel.lineage["artifacts"].values()
                   for j in artifact["jobs"])
    with connect() as db:
        # This private bulk check expands the entire release in a single query.
        db.timeout = 180
        cursor = db.execute(sql_text(rel))
        while cursor.description is None and cursor.nextset():
            pass
        if cursor.fetchone()[2] != snapshot or not cursor.nextset():
            raise ValueError("Snapshot unavailable")
        rows = cursor.fetchall()
        if len(rows) != expected or any(row[-1] != "MATCH" for row in rows):
            raise ValueError("One or more SQL lineage links changed")
    series = EconomicReader(snapshot).series("OPHNFB")
    annual = series.groupby(series.index.year).mean()
    rates = {}
    for start, end in ((2004, 2014), (2014, 2025)):
        rate = 100 * ((annual[end] / annual[start]) ** (1 / (end - start)) - 1)
        if f"{rate:.3f}%" not in traces[0]["answer"]:
            raise ValueError("H6 growth differs from SQL observations")
        rates[f"OPHNFB {start}-{end}"] = rate
    panels = Panels(rel.path / "panels")
    firms = panels.financials()
    airlines = firms.cik.map(panels.sic()).str.startswith("4512", na=False)
    for year in (2024, 2025):
        group = firms[airlines & (firms.year == year)]
        rate = 100 * group.op_income.sum() / group.revenue.sum()
        if not any(f"{rate:.1f}% in {year}" in row["answer"] for row in traces):
            raise ValueError("H2 margin differs from verified panels")
        rates[f"SIC 4512 {year}"] = rate
    return {"links": len(rows), "snapshot": snapshot, "rates": rates}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--existing")
    parser.add_argument("--sql-check", action="store_true")
    args = parser.parse_args()
    directory = args.directory.resolve()
    if directory == (ROOT / "build").resolve():
        raise ValueError("Use a private drill directory")
    settings = replace(load_settings(dotenv={}, environ={}), build_dir=directory,
                       embedding_model=LocalIndex.model)
    rel = release.open_release(settings, args.existing) if args.existing else candidate(settings, directory / "research")
    print(rel.release_id, flush=True)
    evidence = exercise(settings, rel)
    (directory / "answer-traces.json").write_text(json.dumps(dict(release=rel.release_id, traces=evidence), indent=2))
    if args.sql_check:
        checks = compare_sql(rel, evidence)
        (directory / "numerical-checks.json").write_text(json.dumps(checks, indent=2))
        print(checks)
    print(len(evidence), "verified offline answer traces")
