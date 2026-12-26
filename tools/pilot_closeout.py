"""Reconcile two simulated P04 waves against local audited evidence. No live approval."""
import argparse
import json
import math
from pathlib import Path
import statistics
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rag.agent.audit import AuditLog
from tools.pilot_review import Answer, Form, IDS, ROSTER, TASKS, build, review, scorecard


def require(condition, error):
    if not condition:
        raise ValueError(error)


def reconcile(walk, week, freeze, records):
    require(walk["simulation"] is True and walk["week"] == week and
            walk["release"] == freeze["release"] and walk["snapshot"] == freeze["snapshot"],
            "Wrong wave or release")
    expected = {(a, task) for a in ROSTER for task in IDS}
    prompts = {t["id"]: t["prompt"] for t in TASKS}
    pending = dict(records)
    answers = {a: {} for a in ROSTER}
    timings = {k: [] for k in IDS}
    for row in walk["tasks"]:
        user, task = row["analyst"], row["task"]
        require((user, task) in expected, "Unexpected or duplicate task")
        expected.remove((user, task))
        r = pending.pop(row["record"], None)
        require(r and r["event"] == "answer" and r["user"] == user and
                r["release_id"] == freeze["release"] and r["release_digest"] == freeze["digest"] and
                r["question"] == prompts[task] and r["answer"] == row["answer"], "Record mismatch")
        require(r["ok"] and not r["flagged"] and r["verification"]["passed"], "Failed verification")
        require(sorted(row["sources"]) == r["cited_sources"] and
                bool(row["sources"]) == (task != "refusal"), "Citation mismatch")
        ms = r["duration_ms"]
        timings[task].append(ms)
        answers[user][task] = Answer(outcome="pass", checked=len(row["sources"]),
                                     seconds=ms / 1000, record=row["record"])
    require(not pending and not expected, "Incomplete coverage or surplus records")
    forms = [Form(simulation=True, week=week, analyst=user, release=freeze["release"], answers=tasks)
             for user, tasks in answers.items()]
    return forms, {k: dict(n=len(v), median_ms=statistics.median(v),
                           p95_ms=sorted(v)[math.ceil(.95 * len(v)) - 1]) for k, v in timings.items()}


def closeout(base, freeze, out):
    forms, timings, seen = [], {}, set()
    for week in (1, 2):
        folder = base / f"week{week}"
        walk = json.loads((folder / "walk.json").read_bytes())
        audit = AuditLog(folder / "audit")
        require(not audit.verify(), "Audit integrity failure")
        rows = [r for _, _, r in audit.records()]
        records = {r["record_id"]: r for r in rows}
        require(len(records) == len(rows) and seen.isdisjoint(records), "Reused audit records")
        seen.update(records)
        weekly, timings[week] = reconcile(walk, week, freeze, records)
        forms.extend(weekly)
    report = review(forms, freeze["release"])
    report.update(timings=timings, live_approval=False, p05_ready=False,
                  scope="Scripted tasks and source ID checks only. No human feedback or provider latency.")
    out.mkdir(parents=True, exist_ok=False)
    (out / "results.json").write_text(json.dumps(report, indent=2))
    (out / "results.md").write_text(scorecard(report) + "\n\n" + report["scope"], encoding="utf-8")
    # Keep deliberately injected issues and missing feedback out of observed results.
    example = dict(walk, tasks=[r for r in walk["tasks"] if r["analyst"] == ROSTER[0]])
    build(example, out / "injected")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("base", "freeze", "out"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    closeout(args.base, json.loads(args.freeze.read_bytes()), args.out)
