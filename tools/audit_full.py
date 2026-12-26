"""Review a frozen P03 paired run offline. Exit 1 for a valid but blocked release."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import duckdb
from rag.agent.orchestrator import DEFAULT_EFFORT
from rag.config import load_settings
from rag.eval import golden, run
from rag.eval.meter import EMBED, reconcile
from rag.lineage import identity
from rag.release import open_release
from rag.sources import sha256
from rag.tools.toolset import Toolset


def require(ok, message):
    if not ok:
        raise ValueError(message)


def paired(report, items, rows):
    expected = {i["id"]: (i["category"], i["question"]) for i in items}
    require(len(expected) == len(items) == report["items_run"] == len(golden.ITEMS), "Invalid question set")
    groups = {"B0": {}, "B1": {}}
    for row in rows:
        r = run.Result(**row)
        require(r.system in groups and r.id not in groups[r.system], "Unexpected or duplicate result")
        require(expected.get(r.id) == (r.category, r.question) and not r.error, "Invalid answer record")
        groups[r.system][r.id] = r
    failures, incomplete = {}, {}
    for name, group in groups.items():
        require(group.keys() == expected.keys(), "Missing answers")
        require(run.metrics(list(group.values())) == report[name], "Metrics mismatch")
        failures[name] = [key for key, result in group.items() if not result.passed]
        incomplete[name] = [key for key, result in group.items() if not result.ok]
    require(report["authorization"] and report["thresholds"] == run.THRESHOLDS, "Gate configuration drift")
    decision = run.decide(report["B1"], report["authorization"], report["B0"], True)
    require(decision == report["decision"], "Decision mismatch")
    return failures, incomplete


def accounting(report, ledger, limit=40):
    usage = report["accounting"]
    require(not report["stopped"] and not usage["stopped"] and not ledger["pending"]
            and ledger["unresolved_usd"] == usage["unresolved_usd"] == 0, "Unsettled run")
    require(ledger["attempts"] == usage["attempts"] > 0
            and ledger["limit_usd"] == report["max_cost_usd"] == limit
            and 0 <= ledger["spent_usd"] == usage["spent_usd"] == report["spent_usd"] <= limit,
            "Spending mismatch")


def audit(base, limit=40):
    pin = json.loads((base / "freeze.json").read_bytes())
    settings = load_settings(environ={"RAG_BUILD_DIR": str(base.resolve()), "OPENAI_EMBEDDING_MODEL": EMBED}, dotenv={})
    rid = pin["release"]
    rel = open_release(settings, rid)
    directory = run.report_dir(settings, rid)
    path = directory / "report.json"
    seal = base / "trusted" / (rid + ".evaluation")
    require(rel.lineage and seal.read_text().strip() == sha256(path), "Missing lineage or invalid seal")
    report = json.loads(path.read_bytes())
    require(report["release_identity"] == identity(rel.manifest) and report["release_id"] == rid
            and rel.manifest["content_digest"] == pin["digest"]
            and rel.manifest["snapshot_id"] == pin["snapshot"] == 4, "Wrong release")
    require(rel.manifest["models"]["embedding_model"] == EMBED, "Wrong embedding model")
    require(report["system"] == pin["system"] == run.system_fingerprint(
        settings.claude_model, settings.claude_provider, DEFAULT_EFFORT), "System drift")
    require(report["full_golden_set"] and report["accounting"]["ledger"] == "usage-full.jsonl",
            "Expected full metered run")
    accounting(report, reconcile(directory / "usage-full.jsonl"), limit)
    folder = directory / report["run"]
    require((folder / "report.json").read_bytes() == path.read_bytes(), "Report copy mismatch")
    tools = Toolset(rel, run._NoEmbedder(settings.embedding_model))
    with duckdb.connect(str(rel.file("analysis.duckdb")), read_only=True) as db:
        resolved = golden.resolve(db, tools.claims, tools.chapters)
    frozen = json.loads((folder / "golden_set.json").read_bytes())
    require(golden.golden_digest(resolved) == pin["questions"] == report["golden_digest"]
            and frozen == json.loads(golden.as_json(resolved)), "Question or expectation drift")
    with (folder / "answers.jsonl").open(encoding="utf-8") as stream:
        failed, incomplete = paired(report, frozen["items"], (json.loads(line) for line in stream))
    eligible, _ = run.promotable(settings, rid)
    return dict(release=rid, paired=report["items_run"], usd=report["spent_usd"],
                failed_items=failed, incomplete_answers=incomplete,
                blocked_by=[g["gate"] for g in report["decision"]["gates"] if not g["ok"]],
                promotable=eligible)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--limit-usd", type=int, choices=(30, 40), default=40,
                        help="Independently authorized ceiling for this run")
    args = parser.parse_args()
    result = audit(args.workspace, args.limit_usd)
    print(json.dumps(result, indent=2))
    sys.exit(0 if result["promotable"] else 1)
