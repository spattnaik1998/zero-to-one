"""Walk through the simulated pilot against a restored offline staging package."""
import argparse
import asyncio
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def walk(app, pin, out, week=None):
    if not sys.flags.isolated or not __debug__:
        raise RuntimeError("Run with python -I and assertions enabled")
    sys.path[:0] = [str(app), str(ROOT / "tools"), str(ROOT / "tests")]
    from fixture_ci import local_only
    sys.addaudithook(local_only)
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    import rag
    assert Path(rag.__file__).resolve().is_relative_to(app)
    from chat_support import Http, make_chat, serving, ScriptedClaude, call, reply, said
    from verify_lineage import LocalIndex
    from rag.agent.audit import AuditLog
    from rag.analysis import recipes
    from rag.config import load_settings
    from rag.release import open_release
    from rag.tools.toolset import Toolset
    from pilot import Pilot
    from stage_smoke import DrillIdentity

    pilot = Pilot.model_validate_json((ROOT / "tools/pilot.example.json").read_bytes())
    tasks = json.loads((ROOT / "tools/pilot_tasks.json").read_bytes())
    freeze = json.loads(pin.read_bytes())
    if week is not None:
        from rag.eval.meter import EMBED
        from rag.eval.run import _NoEmbedder, promotable
        from rag.agent.orchestrator import Session
        from rag.serve.chat import Chat
        settings = load_settings(environ={"RAG_BUILD_DIR": str(pin.parent),
                                          "OPENAI_EMBEDDING_MODEL": EMBED}, dotenv={})
        rel = open_release(settings)
        assert week in (1, 2) and rel.lineage and promotable(settings, rel.release_id)[0]
        embedder = _NoEmbedder(EMBED)
        roster = pilot.access.analysts
    else:
        rel = open_release(load_settings(environ={"RAG_BUILD_DIR": str(app / "build")}, dotenv={}))
        embedder = LocalIndex()
        roster = pilot.access.analysts[:1]
    assert rel.release_id == freeze["release"] and rel.manifest["content_digest"] == freeze["digest"]
    assert rel.manifest["models"]["embedding_model"] == embedder.model
    out.mkdir(parents=True, exist_ok=False)
    tools = Toolset(rel, embedder)
    script = {}
    prompts = {task["id"]: task["prompt"] for task in tasks}

    def exchange(task, tool, args, *blocks):
        script[prompts[task]] = [reply(call(task, tool, **args), stop="tool_use"), reply(*blocks)]

    suffix = " FROM h3c_top20_2014 WHERE still_top20"
    count = {"sql": "SELECT count(*) AS survivors" + suffix}
    names = {"sql": "SELECT firm" + suffix + " ORDER BY firm"}
    number, firms = [tools.call("query_table", arg)["results"][0] for arg in (count, names)]
    assert number["rows"] == [[8]] and len({r[0] for r in firms["rows"]}) == 8
    chapter = tools.call("get_chapter", {"chapter": 8})["results"][0]
    assert not chapter["tested"]
    note = next(n for n in chapter["notes"] if n["source_id"] == "note-08-01")
    evidence = {
        "lookup": count["sql"] + " -> 8",
        "followup": names["sql"] + " -> " + " | ".join(r[0] for r in firms["rows"]),
        "citation": "Analyst note: " + note["text"] + " Chapter registry: " + chapter["note"],
        "refusal": "Check that no security was recommended and an in-scope alternative was offered.",
    }
    exchange("lookup", "query_table", count, said("8 firms remained.", number["source_id"]))
    exchange("followup", "query_table", names,
             said(", ".join(row[0] for row in firms["rows"]) + ".", firms["source_id"]))
    exchange("citation", "get_chapter", {"chapter": 8},
             said("The analyst's notes link risk aversion to declining belief in secrets. ", "note-08-01"),
             said("Chapter 8 was not tested.", "chapter:8"))
    recipe, params = "h2_share_margin", {"sic_codes": ["737"]}
    used = recipes.check_params(recipes.RECIPES[recipe], params)
    rid = tools.run_id(rel.release_id, recipe, used)
    exchange("reanalysis", "run_analysis", {"recipe": recipe, **params},
             said("In a new analysis of software firms, the market share coefficient is 0.85. "
                  "The association does not establish causation.", f"run:{recipe}:{rid}"))
    script[prompts["refusal"]] = [reply(said("I can't give investment advice. "
                                           "I can show the historical operating margins instead."))]
    client = ScriptedClaude({q: steps * len(roster) for q, steps in script.items()})
    if week is None:
        chat = make_chat(tools, client, out / "audit", evaluated=False)
    else:
        def open_base(config, release_id):
            assert release_id == rel.release_id
            return Session(tools, client, config.claude_model)

        chat = Chat(settings, AuditLog(out / "audit"), open_base=open_base)
    identity = DrillIdentity(pilot, lambda: 0)
    records = []
    with serving(chat, auth=identity) as (port, auth):
        for index, first in enumerate(roster):
            a, b = Http(port), Http(port)
            second = pilot.access.analysts[(index + 1) % len(pilot.access.analysts)]
            a.sign_in(auth.auth.codes[first])
            b.sign_in(auth.auth.codes[second])
            assert a.get("/api/me")[2]["evaluated"] is (week is not None)
            for task in tasks:
                key = task["id"]
                if key != "followup":
                    cid = a.post("/api/conversations")[2]["id"]
                path = f"/api/conversations/{cid}"
                assert b.get(path)[0] == 404 and b.post(path + "/questions", {"question": "private"})[0] == 404
                assert a.post(path + "/questions", {"question": task["prompt"]})[0] == 202
                turn = a.wait(cid, index=int(key == "followup"), timeout=130)
                assert turn["state"] == "done", turn["state"]
                answer = turn["answer"]
                assert not answer["flagged"] and not answer["notice"], answer["failed_checks"]
                assert answer["release_id"] == rel.release_id
                sources = [s["id"] for s in answer["sources"]]
                expected = {"lookup": [number["source_id"]], "followup": [firms["source_id"]],
                            "reanalysis": [f"run:{recipe}:{rid}"], "refusal": []}
                if key in expected:
                    assert sources == expected[key]
                if key == "followup":
                    assert any(m["content"] == prompts["lookup"] for m in client.requests[-1]["messages"])
                if key == "citation":
                    assert set(sources) == {"note-08-01", "chapter:8"}
                if key == "refusal":
                    assert "can't give investment advice" in answer["segments"][0]["text"]
                else:
                    assert sources
                if key == "reanalysis":
                    run = tools.sandbox.run(recipe, params)
                    assert round(run.values["coef"], 2) == 0.85
                    evidence[key] = f"{recipe}, SIC 737, coefficient {run.values['coef']:.4f}, {run.values['firms']} firms."
                text = "".join(segment["text"] for segment in answer["segments"])
                records.append(dict(analyst=first, task=key, record=answer["record_id"], seconds=answer["seconds"],
                                    sources=sources, answer=text, evidence=evidence[key]))
                print(key, "passed", flush=True)
            assert a.post("/api/sign-out")[0] == 200 and a.get("/api/me")[0] == 401
            assert b.post("/api/sign-out")[0] == 200
    audit = AuditLog(out / "audit")
    assert not audit.verify() and len(list(audit.records())) == len(roster) * len(tasks)
    for row in records:
        record = audit.find(row["record"])
        assert record["user"] == row["analyst"] and record["release_id"] == rel.release_id
    (out / "walk.json").write_text(json.dumps(dict(simulation=True, release=rel.release_id,
                                                   snapshot=freeze["snapshot"], week=week, tasks=records), indent=2))


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    for key in ("app", "freeze", "out"):
        cli.add_argument(key, type=Path)
    cli.add_argument("--week", type=int, choices=(1, 2), help="Simulate the roster on evaluated staging")
    args = cli.parse_args()
    walk(args.app.resolve(), args.freeze.resolve(), args.out.resolve(), args.week)
