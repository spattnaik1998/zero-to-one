"""Offline evaluation plumbing only. Never writes to the production evaluation store."""
import argparse
from collections import Counter
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def extract(question, blocks):
    """Choose evidence by lexical overlap, without consulting scoring expectations."""
    words = set(re.findall(r"\w{3,}", question.lower()))
    def rank(block):
        text = block["title"] + " " + block["content"][0]["text"]
        return len(words.intersection(re.findall(r"\w{3,}", text.lower())))
    usable = [b for b in blocks if b["type"] == "search_result" and b.get("content")]
    if not usable:
        return "No matching evidence.", []
    top = max(usable, key=rank)
    return top["content"][0]["text"][:450], [top["source"]]


class Simulator:
    def __init__(self):
        self.messages = SimpleNamespace(create=self.create)
        self.beta = self

    def create(self, **params):
        from chat_support import reply, said, call
        messages = params["messages"]
        first = messages[0]["content"]
        if isinstance(first, list):
            text, sources = extract(first[-1]["text"], first[:-1])
        elif len(messages) == 1:
            h = re.search(r"\bH[1-8]\b", first)
            action = (call("lookup", "get_claim", id=h.group()) if h else
                      call("lookup", "find_data", query=first, k=3))
            return self.response(reply(action, stop="tool_use"))
        else:
            blocks = [b for msg in messages if msg["role"] == "user" and isinstance(msg["content"], list)
                      for tool in msg["content"] if tool["type"] == "tool_result"
                      and isinstance(tool["content"], list) for b in tool["content"]]
            text, sources = extract(first, blocks)
        return self.response(reply(said(text, *sources)))

    @staticmethod
    def response(response):
        response.model = "offline-extractive"
        response.usage = SimpleNamespace(input_tokens=0, output_tokens=0,
                                         cache_read_input_tokens=0, cache_creation_input_tokens=0)
        return response


def main(app, evidence, phase):
    require(sys.flags.isolated, "Use python -I")
    sys.path[:0] = [str(app), str(ROOT / "tools"), str(ROOT / "tests")]
    from fixture_ci import local_only
    sys.addaudithook(local_only)
    import duckdb
    import rag
    require(Path(rag.__file__).resolve().is_relative_to(app), "Unexpected runtime")
    from verify_lineage import LocalIndex
    from rag.agent.orchestrator import Session
    from rag.config import load_settings
    from rag.eval import golden, run
    from rag.release import open_release
    from rag.tools.toolset import Toolset
    build = app / "build"
    settings = replace(load_settings(environ={}, dotenv={}), build_dir=build, embedding_model=LocalIndex.model)
    release_path, = [p for p in (build / "releases").iterdir() if p.is_dir()]
    rel = open_release(settings, release_path.name)
    require(rel.manifest["models"]["embedding_model"] == LocalIndex.model, "Drill release required")
    tools = Toolset(rel, LocalIndex())
    model = "offline-extractive"
    session = Session(tools, Simulator(), model, provider="simulation")
    with duckdb.connect(str(rel.file("analysis.duckdb")), read_only=True) as con:
        resolved = golden.resolve(con, tools.claims, tools.chapters)
    require(len(resolved) == len({r.item.id for r in resolved}) == 150 and
            Counter(r.item.category for r in resolved) == golden.COUNTS, "Unexpected question set")
    frozen = dict(release=rel.release_id, digest=rel.manifest["content_digest"],
                  snapshot=rel.manifest["snapshot_id"], questions=golden.golden_digest(resolved),
                  counts=golden.COUNTS, system=run.system_fingerprint(model, session.provider, session.effort),
                  harness=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    pin = evidence / "freeze.json"
    if phase == "freeze":
        evidence.mkdir(parents=True, exist_ok=False)
        pin.write_text(json.dumps(frozen, indent=2))
        (evidence / "questions.json").write_text(golden.as_json(resolved), encoding="utf-8")
        print(rel.release_id, frozen["questions"], len(resolved))
        return
    require(json.loads(pin.read_bytes()) == frozen, "Freeze drift")
    # Isolated report directory. Never create an evaluation seal for the simulation.
    review = replace(settings, build_dir=evidence)
    out = run.report_dir(review, rel.release_id)
    if phase == "evaluate":
        require(not out.exists(), "Use a fresh run directory")
        report = run.evaluate(session, baseline=run.Baseline(tools, Simulator(), model, provider="simulation"),
                              workers=2, out_dir=out, settings=None)
        for system in ("B0", "B1"):
            print(system, report[system]["answered"], report[system]["errors"][:2])
        return
    report = json.loads((out / "report.json").read_bytes())
    require(report["system"] == frozen["system"] and report["golden_digest"] == frozen["questions"]
            and report["full_golden_set"] and report["items_run"] == 150, "Evaluation drift")
    for system in ("B0", "B1"):
        require(report[system]["answered"] == 150 and not report[system]["errors"], "Incomplete run")
    checks = report["authorization"] + [run.check_candidates_are_not_releases(settings)]
    require(all(c["refused"] for c in checks), "Authorization regression")
    approved, reason = run.promotable(review, rel.release_id)
    require(not approved and not report["decision"]["passed"], "Unexpected approval")
    result = dict(simulation=True, promotion=False, reason=reason, authorization=len(checks),
                  active_pilot=False, model_spend_usd=report["spent_usd"])
    (evidence / "decision.json").write_text(json.dumps(result, indent=2))
    print(result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=["freeze", "evaluate", "verify"])
    parser.add_argument("app", type=Path)
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    main(args.app.resolve(), args.evidence.resolve(), args.phase)
