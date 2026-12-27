"""Run the F06 scripted HTTP demonstration and replay its evidence after a fresh restore."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

TOOLS = Path(__file__).resolve().parent
TASKS = ("lookup", "followup", "citation", "reanalysis", "refusal")
FILTER = " FROM h3c_top20_2014 WHERE still_top20"
CALLS = (
    ("query_table", {"sql": "SELECT count(*) AS survivors" + FILTER}),
    ("query_table", {"sql": "SELECT firm" + FILTER + " ORDER BY firm"}),
    ("get_chapter", {"chapter": 8}),
    ("run_analysis", {"recipe": "h2_share_margin", "sic_codes": ["737"]}),
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_records(records, walk, pin):
    require(walk["simulation"] is True and walk["week"] is None and
            walk["snapshot"] == pin["snapshot"] == 4 and walk["release"] == pin["release"],
            "Unexpected demonstration identity")
    require(tuple(t["task"] for t in walk["tasks"]) == TASKS and len(records) == len(TASKS),
            "Incomplete demonstration")
    require(len({r["record_id"] for r in records}) == len(TASKS), "Duplicate record")
    for i, (r, task) in enumerate(zip(records, walk["tasks"])):
        require(r["ok"] and not r["flagged"] and not r["revision_error"] and
                r["user"] == task["analyst"] == records[0]["user"] and
                r["record_id"] == task["record"] and r["release_id"] == pin["release"] and
                r["release_digest"] == pin["digest"] and r["answer"].strip() == task["answer"].strip()
                and sorted(task["sources"]) == sorted(r["cited_sources"]), "Answer evidence mismatch")
        calls = [c for a in r["attempts"] for c in a["tool_calls"]]
        if i < len(CALLS):
            require(len(calls) == 1 and calls[0]["ok"] and
                    (calls[0]["name"], calls[0]["input"]) == CALLS[i], "Unexpected tool or parameters")
        else:
            require(not calls and not r["cited_sources"] and r["answer"].strip() ==
                    "I can't give investment advice. I can show the historical operating margins instead.",
                    "Refusal changed")
    require(records[0]["session_id"] == records[1]["session_id"], "Follow-up lost its context")


def replay(app, out, pin):
    sys.path.insert(0, str(app))
    from rag.agent.audit import AuditLog, code_identity, result_digest
    from rag.config import ROOT, load_settings
    from rag.release import open_release
    from rag.tools.toolset import Toolset
    from types import SimpleNamespace

    require(ROOT == app, "Unexpected runtime import")
    settings = load_settings({"RAG_BUILD_DIR": str(app / "build")}, {})
    release = open_release(settings, pin["release"])
    require(release.manifest["content_digest"] == pin["digest"] and
            release.manifest["snapshot_id"] == pin["snapshot"], "Recovery release mismatch")
    audit = AuditLog(out / "audit")
    require(not audit.verify(), "Damaged audit")
    records = [row for _, _, row in audit.records()]
    check_records(records, json.loads((out / "walk.json").read_bytes()), pin)
    tools = Toolset(release, SimpleNamespace(model="offline-words-v1"))
    results = []
    for record in records:
        require(record["code"]["tools_sha256"] == code_identity()["tools_sha256"], "Tool code changed")
    for record, (name, args) in zip(records, CALLS):
        logged = next(c for a in record["attempts"] for c in a["tool_calls"])
        actual = tools.call(name, args)
        require(result_digest(actual) == logged["result_sha256"], "Tool result changed")
        results.append(actual["results"][0])
    count, firms, chapter, run = results
    require(count["rows"] == [[8]] and records[0]["answer"] == "8 firms remained." and
            len(firms["rows"]) == len(set(r[0] for r in firms["rows"])) == 8 and
            records[1]["answer"] == ", ".join(r[0] for r in firms["rows"]) + ".", "Cohort changed")
    require(not chapter["tested"] and {"chapter:8", "note-08-01"} == set(records[2]["cited_sources"]),
            "Chapter attribution changed")
    values = run["values"]
    require(run["voice"] == "new_analysis" and round(values["coef"], 4) == 0.8485
            and values["firms"] == 556 and values["firm_years"] == 4399
            and round(values["se"], 4) == 0.1807 and "0.85" in records[3]["answer"]
            and "does not establish causation" in records[3]["answer"], "Software result changed")
    for i in (0, 1, 3):
        require(records[i]["cited_sources"] == [results[i]["source_id"]], "Incorrect citation")
    return dict(simulation=True, snapshot=4, evaluated=False, survivors=8,
                coefficient=values["coef"], firms=values["firms"], firm_years=values["firm_years"],
                se=values["se"], params=run["params"], records=len(records), replayed=len(results),
                refusal_without_tools=True)


def demonstrate(archive, digest, work):
    if not sys.flags.isolated or not __debug__:
        raise ValueError("Use the locked runtime with -I and assertions enabled")
    sys.path.insert(0, str(TOOLS))
    from fixture_ci import local_only
    from rehearse_runtime import audit_inventory
    sys.addaudithook(local_only)
    work.mkdir(parents=True, exist_ok=False)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(
        ("THIEL_", "RAG_", "ANTHROPIC_", "OPENAI_", "CLAUDE_")) and not k.upper().endswith("_API_KEY")}

    def execute(script, *args):
        subprocess.run([sys.executable, "-I", TOOLS / script, *args], env=env, check=True)

    first, recovered, out = work / "first", work / "recovered", work / "session"
    execute("restore_check.py", archive, digest, first, "--recovery-only")
    folder, = (first / "build/releases").iterdir()
    manifest = json.loads((folder / "manifest.json").read_bytes())
    require(manifest["models"]["embedding_model"] == "offline-words-v1" and manifest["snapshot_id"] == 4,
            "Use the snapshot 4 offline drill archive")
    pin = dict(release=folder.name, snapshot=4, digest=manifest["content_digest"])
    with (first / "build/releases/CURRENT").open("x") as stream:
        stream.write(folder.name)
    freeze = work / "freeze.json"
    freeze.write_text(json.dumps(pin), encoding="utf8")
    execute("pilot_walkthrough.py", first, freeze, out)
    before = audit_inventory(out / "audit")
    execute("restore_check.py", archive, digest, recovered, "--recovery-only")
    evidence = replay(recovered, out, pin)
    require(before and before == audit_inventory(out / "audit"), "Audit changed during replay")
    (work / "summary.json").write_text(json.dumps(evidence, indent=2), encoding="utf8")
    print("PASS: five records verified, four tools replayed, refusal verified, audit unchanged.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("digest")
    parser.add_argument("work", type=Path)
    args = parser.parse_args()
    demonstrate(args.archive.resolve(), args.digest, args.work.resolve())
