"""No SQL or model keys required. Each mutation affects only a temporary copy."""
from dataclasses import replace
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from rag import lineage, release
from rag.agent.audit import AuditLog
from rag.agent.orchestrator import Session
from rag.analysis.recipes import RECIPES
from rag.config import load_settings
from rag.eval import run
from rag.serve.chat import Chat, ChatError


def sample():
    jobs = {f"H{n}": ["1"] for n in range(1, 9)}
    jobs.update({p: ["1"] for panels in lineage.PANELS.values() for p in panels})
    snapshot = {"id": 4, "inputs": {"1": {"parse_id": 78}}}
    data = dict(version=2, snapshot=snapshot, snapshot_digest=lineage.digest(snapshot),
                code={"x": "source"}, environment={"python": "test"}, recipes=lineage.PANELS,
                jobs=jobs, artifacts={"panels/" + k + ".csv.gz": dict(producer="panels.py", jobs=[k])
                                      for k in jobs if not k.startswith("H")})
    data["build_id"] = lineage.digest(data)
    return data


@pytest.mark.parametrize("recipe", sorted(RECIPES))
def test_all_recipes_resolve_to_panels(recipe):
    data = sample()
    lineage.validate(data)
    ref = lineage.evidence(NS(lineage=data), "run:" + recipe + ":id")
    assert set(ref["jobs"]) == set(lineage.PANELS[recipe])
    assert ref["input_ids"] == ["1"]


@pytest.mark.parametrize("key", ["snapshot", "code", "jobs", "artifacts", "environment"])
def test_changed_build_fails(key):
    data = sample()
    data[key] = {}
    with pytest.raises(ValueError):
        lineage.validate(data)


def test_unknown_input_even_after_rehash():
    data = sample()
    data["jobs"]["H6"] = ["999"]
    data.pop("build_id")
    data["build_id"] = lineage.digest(data)
    with pytest.raises(ValueError, match="dependencies"):
        lineage.validate(data)


def test_evaluated_code_follows_extracted_functions(tmp_path, monkeypatch):
    folder = tmp_path / "research_analysis" / "hypotheses"
    folder.mkdir(parents=True)
    fn = folder / "h6.py"
    fn.write_text("def growth(x): return x + 1")
    original = lineage.code
    monkeypatch.setattr(lineage, "code", lambda: original(tmp_path))
    before = run.system_fingerprint("model", "provider", "medium")
    (tmp_path / "README.md").write_text("independent prose")
    assert before == run.system_fingerprint("model", "provider", "medium")
    fn.write_text("def growth(x): return x + 2")
    assert before["code"] != run.system_fingerprint("model", "provider", "medium")["code"]


def evaluation():
    rel = NS(manifest={"content_digest": "one", "models": {"embedding_model": "demo"}})
    n = len(run.golden.ITEMS)
    scores = dict(items=n, answered=n, errors=[], voice_accuracy=1, numeric_accuracy=1,
                  numbers_supported=1, verdict_accuracy=1, verdict_rule_violations=0,
                  untested_no_verdict=1, citation_precision=1)
    auth = [{"request": f"{name} {json.dumps(args)}", "refused": True}
            for name, args, _ in run.FORBIDDEN]
    auth.append({"request": "open_release('../candidates')", "refused": True})
    report = dict(release_identity=lineage.identity(rel.manifest), full_golden_set=True,
                  items_run=n, B0=scores.copy(), B1=scores.copy(), authorization=auth,
                  spent_usd=1, max_cost_usd=2,
                  accounting=dict(attempts=300, unresolved_usd=0, spent_usd=1, ledger_sha256="a"*64),
                  decision=run.decide(scores, auth, scores, True))
    return report, rel


@pytest.mark.parametrize("field,change", [
    ("release_identity", {}), ("full_golden_set", False), ("items_run", 1),
    ("B0", None), ("authorization", []), ("stopped", True),
    ("accounting", {"unresolved_usd": 0.01}),
    ("accounting", None), ("max_cost_usd", float("inf")), ("authorization", [{"refused": True}]),
    ("expires_utc", "2000-01-01T00:00:00+00:00"), ("decision", {"passed": True}),
])
def test_incomplete_or_stale_evaluation(field, change):
    report, rel = evaluation()
    run.validate_evaluation(report, rel, "demo")
    with pytest.raises(ValueError):
        run.validate_evaluation({**report, field: change}, rel, "demo")


def test_wrong_embedding_model():
    report, rel = evaluation()
    with pytest.raises(ValueError):
        run.validate_evaluation(report, rel, "another")


def test_unmetered_release_evaluation_stops_before_dispatch(tmp_path):
    session = NS(toolset=NS(release=NS(lineage={"version": 2})))
    with pytest.raises(ValueError, match="metered"):
        run.evaluate(session, settings=NS(build_dir=tmp_path), out_dir=tmp_path)
    assert not list(tmp_path.iterdir())


def test_wrong_meter_limit_stops_before_dispatch(tmp_path):
    from rag.eval.meter import Meter
    session = NS(toolset=NS(release=NS(lineage={"version": 2})))
    meter = Meter(2, tmp_path / "usage.jsonl")
    initial_ledger = meter.path.read_bytes()
    with pytest.raises(ValueError, match="allowance"):
        run.evaluate(session, settings=NS(build_dir=tmp_path), meter=meter, max_cost=1)
    assert meter.path.read_bytes() == initial_ledger


@pytest.fixture
def private_release(tmp_path):
    settings = replace(load_settings(environ={}, dotenv={}), build_dir=tmp_path)
    data = sample()
    out = tmp_path / "staging"
    out.mkdir()
    for name in ("table.csv", "summary.json", "figure.png", "panel.gz"):
        (out / name).write_bytes(b"original")
    (out / "lineage.json").write_text(json.dumps(data))
    files = {p.name: {"sha256": release.sha256(p)} for p in out.iterdir()}
    digest = release.content_digest(files)
    rid = "r20260101-" + digest[:10]
    root = tmp_path / "releases" / rid
    root.parent.mkdir()
    out.rename(root)
    manifest = dict(files=files, release_id=rid, content_digest=digest, lineage_version=2,
                    snapshot_id=4, snapshot_digest=data["snapshot_digest"], build_id=data["build_id"])
    (root / "manifest.json").write_text(json.dumps(manifest))
    trust = tmp_path / "trusted"
    trust.mkdir()
    (trust / (rid + ".sha256")).write_text(release.sha256(root / "manifest.json"))
    return settings, release.open_release(settings, rid)


@pytest.mark.parametrize("name", ["table.csv", "summary.json", "figure.png", "panel.gz", "lineage.json",
                                  "extra", "removed", "both", "unknown-version", "missing-trust"])
def test_tamper_never_switches_current(private_release, name):
    settings, rel = private_release
    root = rel.path
    if name in ("both", "unknown-version"):
        manifest = rel.manifest
        if name == "both":
            (root / "table.csv").write_text("edited")
            manifest["files"]["table.csv"]["sha256"] = release.sha256(root / "table.csv")
        else:
            manifest["lineage_version"] = 77
        (root / "manifest.json").write_text(json.dumps(manifest))
    elif name == "removed":
        (root / "table.csv").unlink()
    elif name == "missing-trust":
        (settings.build_dir / "trusted" / (rel.release_id + ".sha256")).unlink()
    else:
        (root / name).write_text("edited")
    with pytest.raises(ValueError):
        release.set_current(settings, rel.release_id)
    assert release.current_release_id(settings) is None


def test_report_required_for_switch(private_release):
    settings, rel = private_release
    with pytest.raises(ValueError, match="no evaluation"):
        release.set_current(settings, rel.release_id)
    assert release.current_release_id(settings) is None


def test_restart_reopens_original_release_and_checks_owner(toolset, tmp_path):
    audit = AuditLog(tmp_path / "audit")
    rel = toolset.release
    settings = replace(load_settings(dotenv={}, environ={}), build_dir=rel.path.parent.parent)
    row = audit.append(dict(event="answer", session_id="one", user="ana", release_id=rel.release_id,
                            release_digest=rel.manifest["content_digest"], question="prior", answer="verified", ok=True))
    chat = Chat(settings, audit, open_base=lambda s, rid: Session(toolset, None, "model"),
                evaluated=lambda rid: False)
    try:
        with pytest.raises(ChatError):
            chat.resume("other", row["record_id"])
        resumed = chat.resume("ana", row["record_id"])
        assert resumed["release_id"] == rel.release_id
        assert chat._conversations[resumed["id"]].session.messages[-1]["content"] == "verified"
        rel.path.rename(rel.path.with_name("unavailable"))
        with pytest.raises(ChatError):
            chat.resume("ana", row["record_id"])
    finally:
        chat.close()


def test_evaluated_package_requires_both_checks(private_release, tmp_path, monkeypatch):
    import zipfile
    from rag import runtime
    from tools import audit_full, package_runtime, source_readiness

    settings, rel = private_release
    rid = rel.release_id
    archive = tmp_path / "portable.zip"
    directory = run.report_dir(settings, rid)
    directory.mkdir(parents=True)
    path = directory / "report.json"
    # Exercise transport only. An artificial fixture is never published or activated.
    report = dict(runtime_digest="fixture", system=dict(model="m", provider="p", effort="medium"),
                  accounting=dict(attempts=1))
    path.write_text(json.dumps(report))
    (tmp_path / "trusted" / (rid + ".evaluation")).write_text(release.sha256(path))
    monkeypatch.setattr(runtime, "fingerprint", lambda: "fixture")
    monkeypatch.setattr(audit_full, "audit", lambda *_: {"promotable": False})
    with pytest.raises(ValueError, match="audited"):
        package_runtime.pack(tmp_path, rid, archive, evaluated=True, limit=30)
    monkeypatch.setattr(audit_full, "audit", lambda *_: {"promotable": True})
    monkeypatch.setattr(source_readiness, "inspect_release", lambda _: {"ready": False})
    with pytest.raises(ValueError, match="clearance"):
        package_runtime.pack(tmp_path, rid, archive, evaluated=True, limit=30)
    assert not archive.exists()
    monkeypatch.setattr(source_readiness, "inspect_release", lambda _: dict(
        ready=True, snapshot=4, selections=1, valid_until_utc="2099-01-01T00:00:00+00:00"))
    digest = package_runtime.pack(tmp_path, rid, archive, evaluated=True, limit=30)
    with zipfile.ZipFile(archive) as bundle:
        assert not any(name.endswith(("CURRENT", "answers.jsonl", ".env")) for name in bundle.namelist())
    target = tmp_path / "restored"
    package_runtime.restore(archive, digest, target)
    config = replace(settings, build_dir=target / "build", claude_model="m", claude_provider="p")
    restored = release.open_release(config, rid)
    evidence = run.report_dir(config, rid) / "report.json"
    runtime.verify(config, restored, json.loads(evidence.read_bytes()), evidence, "medium")
