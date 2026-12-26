"""Loopback drill with simulated identity claims. Never load this adapter in production."""
import argparse
import asyncio
from dataclasses import replace
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


class DrillIdentity:
    """Map pre-issued synthetic identities. Never accept roles from HTTP input."""
    def __init__(self, pilot, clock):
        from rag.serve.auth import Auth
        self.pilot, self.clock = pilot, clock
        group = pilot.access.analyst_group
        self.claims = {p: [group] for p in pilot.access.analysts}
        self.claims.update({p: [pilot.access.operator_group] for p in pilot.access.operators})
        self.auth = Auth(self.claims, clock=clock)
        self.deadlines = {}
        self.enabled = True

    def sign_in(self, code):
        signed = self.auth.sign_in(code)
        if signed:
            token, user = signed
            self.deadlines[token] = self.clock() + self.pilot.hosting.session_minutes * 60
            if self.user(token):
                return token, user
            self.sign_out(token)

    def user(self, token):
        subject = self.auth.user(token)
        if (self.enabled and subject and self.deadlines.get(token, 0) > self.clock()
                and self.pilot.access.role(subject, self.claims.get(subject)) == "analyst"):
            return subject
        return None

    def sign_out(self, token):
        self.deadlines.pop(token, None)
        self.auth.sign_out(token)


def run(app, evidence, durable, *, evaluated=False):
    if not sys.flags.isolated or not __debug__:
        raise RuntimeError("Use python -I with assertions enabled")
    sys.path[:0] = [str(app), str(ROOT / "tools"), str(ROOT / "tests")]
    from fixture_ci import local_only
    sys.addaudithook(local_only)
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    import rag
    assert Path(rag.__file__).resolve().is_relative_to(app)
    from pilot import Pilot
    from chat_support import Http, make_chat, serving, ScriptedClaude, call, reply, said
    from verify_lineage import LocalIndex
    from rag.agent.audit import AuditLog
    from rag.config import load_settings
    from rag.release import open_release
    from rag.tools.toolset import Toolset
    pilot = Pilot.model_validate_json((ROOT / "tools/pilot.example.json").read_bytes())
    frozen = json.loads((evidence / "freeze.json").read_bytes())
    from rag.eval.meter import EMBED
    from rag.eval.run import _NoEmbedder, promotable
    settings = replace(load_settings(environ={}, dotenv={}), build_dir=app / "build")
    if evaluated:
        # Use the actual local staging pointer and gate, without provider credentials.
        settings = replace(settings, build_dir=evidence, embedding_model=EMBED)
    rel = open_release(settings)
    assert rel.release_id == frozen["release"] and rel.manifest["content_digest"] == frozen["digest"]
    if evaluated:
        assert rel.lineage and rel.manifest["models"]["embedding_model"] == EMBED
        eligible, reason = promotable(settings, rel.release_id)
        if not eligible:
            raise ValueError(reason)
    else:
        assert rel.manifest["models"]["embedding_model"] == LocalIndex.model
    durable.mkdir(parents=True, exist_ok=False)
    now = [0]
    identity = DrillIdentity(pilot, lambda: now[0])
    question = "What is the published H2 conclusion?"
    script = {question: [reply(call("check", "get_claim", id="H2"), stop="tool_use"),
                         reply(said("H2 partly holds.", "claim:H2"))],
              "outage": [ConnectionError("private-diagnostic")]}
    if evaluated:
        from rag.agent.orchestrator import Session
        from rag.serve.chat import Chat

        def open_base(config, release_id):
            assert release_id == frozen["release"]
            tools = Toolset(open_release(config, release_id), _NoEmbedder(EMBED))
            return Session(tools, ScriptedClaude(script), config.claude_model)

        chat = Chat(settings, AuditLog(durable / "audit"), open_base=open_base)
    else:
        chat = make_chat(Toolset(rel, LocalIndex()), ScriptedClaude(script), durable / "audit", evaluated=False)
    with serving(chat, auth=identity) as (port, auth):
        a, b = Http(port), Http(port)
        codes = auth.auth.codes
        first, second = pilot.access.analysts[:2]
        assert a.get("/api/me")[0] == 401
        assert a.post("/api/sign-in", {"code": codes[pilot.access.operators[0]]})[0] == 401
        a.sign_in(codes[first])
        b.sign_in(codes[second])
        assert a.get("/api/me")[2] == {"release_id": rel.release_id, "user": first, "evaluated": evaluated}
        for prompt in ("outage", question):
            cid = a.post("/api/conversations")[2]["id"]
            path = f"/api/conversations/{cid}"
            assert b.get(path)[0] == 404
            start = time.monotonic()
            assert a.post(path + "/questions", {"question": prompt})[0] == 202
            turn = a.wait(cid)
            seconds = time.monotonic() - start
            if prompt == "outage":
                assert turn["state"] == "error" and "private-diagnostic" not in json.dumps(turn)
            else:
                assert turn["state"] == "done" and "H2 partly holds." in turn["answer"]["segments"][0]["text"]
        auth.claims[first] = [pilot.access.operator_group]
        assert a.get("/api/me")[0] == 401
        now[0] += pilot.hosting.session_minutes * 60
        assert b.get("/api/me")[0] == 401
        b.sign_in(codes[second])
        auth.enabled = False
        assert b.get("/api/me")[0] == 401 and a.post("/api/sign-in", {"code": codes[second]})[0] == 401
    log = AuditLog(durable / "audit")
    assert not log.verify() and [row["event"] for _, _, row in log.records()] == ["error", "answer"]
    result = dict(release=rel.release_id, evaluated=evaluated, pilot_access=False, outage_recovered=True,
                  isolation=True, role_revocation=True, expiry=True, audit_verified=True, lookup_seconds=seconds)
    (durable / "smoke.json").write_text(json.dumps(result, indent=2))
    print(result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--evaluated", action="store_true",
                        help="Check the already promoted local release under EVIDENCE using scripted replies")
    for name in ("app", "evidence", "durable"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    run(args.app.resolve(), args.evidence.resolve(), args.durable.resolve(), evaluated=args.evaluated)
