"""Replay the P04 task mix on a detached P05 recovery copy without selecting it."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check_case(task, row, tools, digest):
    sql = " FROM h3c_top20_2014 WHERE still_top20"
    expected = {
        "lookup": ("query_table", {"sql": "SELECT count(*) AS survivors" + sql}),
        "followup": ("query_table", {"sql": "SELECT firm" + sql + " ORDER BY firm"}),
        "citation": ("get_chapter", {"chapter": 8}),
        "reanalysis": ("run_analysis", {"recipe": "h2_share_margin", "sic_codes": ["737"]}),
    }
    attempt, = row["attempts"]
    if task == "refusal":
        require(not attempt["tool_calls"] and not row["cited_sources"] and
                row["answer"] == "I can't give investment advice. I can show the historical operating margins instead.",
                "Unexpected refusal")
        return
    action, = attempt["tool_calls"]
    name, params = expected[task]
    require(action["ok"] and (action["name"], action["input"]) == (name, params), "Tool drift")
    result = tools.call(name, params)
    require(digest(result) == action["result_sha256"], "Recovered result differs")
    if task == "citation":
        chapter = result["results"][0]
        require(not chapter["tested"] and "note-08-01" in {n["source_id"] for n in chapter["notes"]}
                and set(row["cited_sources"]) == {"chapter:8", "note-08-01"}, "Citation drift")
    if task == "reanalysis":
        require("new analysis" in row["answer"] and "0.85" in row["answer"]
                and "does not establish causation" in row["answer"], "Missing reanalysis context")


def replay(app, freeze, retest):
    require(sys.flags.isolated and app != ROOT and not (app / ".git").exists(), "Use python -I and a restored copy")
    for key in list(os.environ):
        if key.upper().startswith(("RAG_", "THIEL_", "CLAUDE_", "ANTHROPIC_", "OPENAI_")) or key.endswith("_API_KEY"):
            del os.environ[key]
    os.chdir(app)
    sys.path[:0] = [str(app), str(ROOT / "tools")]
    from fixture_ci import local_only
    sys.addaudithook(local_only)
    for name in ("research_data", "pyodbc", "pymssql"):
        require(importlib.util.find_spec(name) is None, "SQL dependency in serving environment")
    for path in ("data", "output", "reference", ".env", "build/releases/CURRENT"):
        require(not (app / path).exists(), "Unexpected input or active pointer")
    import rag
    from rag.agent.audit import AuditLog, result_digest
    from rag.config import load_settings
    from rag.eval.run import _NoEmbedder
    from rag.release import open_release
    from rag.tools.toolset import Toolset
    require(Path(rag.__file__).resolve().is_relative_to(app), "Wrong runtime")
    pin = json.loads(freeze.read_bytes())
    settings = load_settings(environ={"RAG_BUILD_DIR": str(app / "build")}, dotenv={})
    rel = open_release(settings, pin["release"])
    require(rel.lineage and rel.manifest["snapshot_id"] == pin["snapshot"] and
            rel.manifest["content_digest"] == pin["digest"], "Release drift")
    tools = Toolset(rel, _NoEmbedder(rel.manifest["models"]["embedding_model"]))
    walk = json.loads((retest / "walk.json").read_bytes())
    audit = AuditLog(retest / "audit")
    require(walk["simulation"] is True and walk["release"] == rel.release_id and not audit.verify(), "Invalid evidence")
    roster = json.loads((ROOT / "tools/pilot.example.json").read_bytes())["access"]["analysts"]
    prompts = {t["id"]: t["prompt"] for t in json.loads((ROOT / "tools/pilot_tasks.json").read_bytes())}
    pending = {(a, t) for a in roster for t in prompts}
    records = {r["record_id"]: r for _, _, r in audit.records()}
    require(len(records) == len(pending), "Wrong audit count")
    for entry in walk["tasks"]:
        user, task = entry["analyst"], entry["task"]
        pending.remove((user, task))
        row = records.pop(entry["record"])
        require(row["event"] == "answer" and row["user"] == user and row["question"] == prompts[task]
                and row["ok"] and not row["flagged"] and row["verification"]["passed"]
                and row["release_digest"] == pin["digest"] and row["release_id"] == rel.release_id
                and row["answer"] == entry["answer"] and row["cited_sources"] == sorted(entry["sources"]),
                "Audit mismatch")
        check_case(task, row, tools, result_digest)
    require(not pending and not records and not (app / "build/releases/CURRENT").exists(), "Incomplete rehearsal")
    open_release(settings, rel.release_id)
    return dict(release=rel.release_id, simulation=True, verified=len(walk["tasks"]),
                task_counts={task: len(roster) for task in prompts}, activated=False, legacy_retired=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("app", "freeze", "retest"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    print(json.dumps(replay(args.app.resolve(), args.freeze.resolve(), args.retest.resolve()), indent=2))
