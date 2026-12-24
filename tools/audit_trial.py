"""Reconcile retained P03 evidence offline. No model clients or provider configuration."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import duckdb
from rag.config import load_settings
from rag.eval import golden, run
from rag.release import open_release
from rag.tools.toolset import Toolset


def require(condition, message):
    if not condition:
        raise ValueError(message)


def audit(base, freeze):
    read = lambda p: json.loads(p.read_bytes())
    summary = read(base / "summary.json")
    pin = read(freeze)
    settings = load_settings(environ={"RAG_BUILD_DIR": str(base.resolve())}, dotenv={})
    rel = open_release(settings, summary["release"])
    tools = Toolset(rel, run._NoEmbedder(rel.manifest["models"]["embedding_model"]))
    with duckdb.connect(str(rel.file("analysis.duckdb")), read_only=True) as db:
        resolved = golden.resolve(db, tools.claims, tools.chapters)
    counts = Counter(r.item.category for r in resolved)
    require(counts == golden.COUNTS == pin["counts"] and len(counts) == 7, "Category drift")
    require(len(resolved) == len({r.item.id for r in resolved}) == 150, "Question ID drift")
    require(golden.golden_digest(resolved) == pin["questions"], "Golden digest drift")
    require(rel.manifest["snapshot_id"] == pin["snapshot"], "Snapshot drift")
    first, retry = [read(base / d / "report.json") for d in summary["reports"]]
    for report in (first, retry):
        require(report["release_id"] == rel.release_id and not report["full_golden_set"]
                and report["items_run"] == 7 and not report["decision"]["passed"], "Unexpected trial")
    require(first["golden_digest"] == retry["golden_digest"] and first["system"] == retry["system"],
            "Incompatible trials")
    require(len(first["B1"]["errors"]) == 7 and first["B0"]["answered"] == retry["B1"]["answered"] == 7,
            "Unexpected attempt history")
    ledger = [json.loads(line) for line in (base / "usage.jsonl").read_bytes().splitlines()]
    total = interrupted = 0
    for i, row in enumerate(ledger):
        # Historical 5-minute cache rates, in billionths of a dollar per token.
        cost = row["input"]*4000 + row["output"]*20000 + row["read"]*200 + row["write"]*5000
        total += cost
        if i < 7:
            interrupted += cost
        require(round(row["cost"]*1e9) == cost and round(row["spent"]*1e9) == total, "Usage mismatch")
    require(round(summary["interrupted_attempt_usd"]*1e9) == interrupted, "Lost interrupted spend")
    # The connectivity probe used 16 input and 4 output tokens.
    estimate = total + summary["openai_tokens"]*20 + 144000
    require(round(summary["estimated_usd"]*1e9) == estimate, "Trial total mismatch")
    system = run.system_fingerprint(first["model"], first["system"]["provider"], first["effort"])
    return dict(release=rel.release_id, snapshot=pin["snapshot"], calls=len(ledger),
                interrupted_usd=interrupted/1e9, total_usd=estimate/1e9, questions=len(resolved),
                categories=counts, digest=pin["questions"], code_matches=system["code"] == first["system"]["code"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trial", type=Path)
    parser.add_argument("freeze", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.trial, args.freeze), indent=2))
