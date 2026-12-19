"""Run with runtime Python -I against a disposable restored copy, never a live directory."""
import argparse
import asyncio
import importlib.util
import os
from pathlib import Path
import shutil
import sys
import tempfile


def check(value, message):
    if not value:
        raise ValueError(message)


def main(app, durable, replay):
    root = Path(__file__).resolve().parents[1]
    check(sys.flags.isolated and __debug__, "Use python -I without optimization")
    check(app != root and not (app / ".git").exists(), "Use a disposable restored package")
    check(not durable.is_relative_to(app) and not app.is_relative_to(durable), "Separate audit storage required")
    for key in list(os.environ):
        if key.upper().startswith(("RAG_", "THIEL_", "OPENAI_", "ANTHROPIC_", "CLAUDE_")) or key.endswith("_API_KEY"):
            del os.environ[key]
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    os.chdir(app)
    sys.path.insert(0, str(app))
    for name in ("research_data", "pyodbc", "pymssql"):
        check(importlib.util.find_spec(name) is None, f"Unexpected SQL component {name}")
    with tempfile.TemporaryDirectory() as folder:
        harness = Path(folder) / "tests"
        harness.mkdir()
        for src in ("tests/chat_support.py", "tools/verify_lineage.py", "tools/fixture_ci.py"):
            shutil.copy(root / src, harness)
        sys.path.insert(1, str(harness))
        from fixture_ci import local_only
        sys.addaudithook(local_only)
        from verify_lineage import LocalIndex, exercise
        from chat_support import Http, make_chat, serving, ScriptedClaude, call, reply, said
        from rag.agent.audit import AuditLog, code_identity, result_digest
        from rag.config import load_settings
        from rag.release import open_release
        from rag.tools.toolset import Toolset
        from rag.serve.chat import ChatError
        build = app / "build"
        release_dir, = (build / "releases").iterdir()
        settings = load_settings(environ={"RAG_BUILD_DIR": str(build)}, dotenv={})
        rel = open_release(settings, release_dir.name)
        check(rel.path == release_dir and rel.lineage, "Unexpected release")
        check(rel.manifest["models"]["embedding_model"] == LocalIndex.model, "Expected a drill index")
        check(all(not p.stat().st_mode & 0o222 for p in build.rglob("*") if p.is_file()), "Writable artifact")
        tools = Toolset(rel, LocalIndex())
        # Only this disposable copy gets a pointer. Never select a deployment release.
        with (build / "releases/CURRENT").open("x") as stream:
            stream.write(rel.release_id)
        audit = AuditLog(durable / "audit")
        question = "What is the published H2 conclusion?"
        client = ScriptedClaude({question: [
            reply(call("step", "get_claim", id="H2"), stop="tool_use"),
            reply(said("H2 partly holds.", "claim:H2"))]})
        chat = make_chat(tools, client, durable / "audit", evaluated=False)
        if not replay:
            from dataclasses import replace
            check(not audit.files(), "Use an empty drill audit directory")
            traces = exercise(replace(settings, build_dir=durable), rel)
            check(len(traces) == 4, "Incomplete analytical exercise")
            with serving(chat) as (port, auth):
                web = Http(port)
                web.sign_in(auth.codes["ana"])
                check(web.get("/api/me")[2]["release_id"] == rel.release_id, "Wrong HTTP release")
                status, _, conversation = web.post("/api/conversations")
                check(status == 201, "Conversation failed")
                cid = conversation["id"]
                check(web.post(f"/api/conversations/{cid}/questions", {"question": question})[0] == 202,
                      "Question failed")
                answer = web.wait(cid)["answer"]
                check(audit.find(answer["record_id"])["answer"] == "H2 partly holds.", "Unexpected HTTP answer")
        check(not audit.verify(), "Invalid audit chain")
        rows = [row for _, _, row in audit.records()]
        check(len(rows) == 5, "Incomplete audit")
        for row in rows:
            check(row["release_id"] == rel.release_id and row["release_digest"] == rel.manifest["content_digest"]
                  and row["code"]["tools_sha256"] == code_identity()["tools_sha256"]
                  and row["ok"] and not row["flagged"], "Invalid answer or pin")
            action, = row["attempts"][0]["tool_calls"]
            actual = tools.call(action["name"], action["input"])
            check(action["ok"] and result_digest(actual) == action["result_sha256"], "Replay mismatch")
        if replay:
            rid = rows[-1]["record_id"]
            chat.resume("ana", rid)
            try:
                chat.resume("ben", rid)
            except ChatError as exc:
                check(exc.status == 404, "Wrong access denial")
            else:
                raise ValueError("Cross-user resume allowed")
            damaged = AuditLog(shutil.copytree(durable / "audit", Path(folder) / "damaged"))
            with damaged.files()[0].open("ab") as out:
                out.write(b"invalid\n")
            check(damaged.verify(), "Damaged audit accepted")
        open_release(settings, rel.release_id)
        print(rel.release_id, "recovered" if replay else "served", len(rows), "verified answers")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("app", type=Path)
    parser.add_argument("durable", type=Path)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    main(args.app.resolve(), args.durable.resolve(), args.replay)
