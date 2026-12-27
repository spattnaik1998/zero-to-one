"""Synthetic portable evaluation and SQL freshness checks. No client data or API calls."""
from datetime import datetime, timedelta
import json
from types import SimpleNamespace as NS

import pytest

from rag import runtime
from rag.sources import sha256
from tools.source_readiness import assess


@pytest.fixture
def selection():
    now = datetime(2026, 12, 26)
    snapshot = {"id": 4, "inputs": {"1": {"parse_id": 12}}}
    row = dict(requested_id=1, snapshot_id=4, parse_id=12, provider="test", owner_name="Example",
               retrieved_utc=now - timedelta(days=1), due_utc=now + timedelta(days=1),
               freshness="FRESH", health_status="HEALTHY")
    return now, snapshot, row


@pytest.mark.parametrize("changes", [dict(owner_name=" "), dict(owner_name="PENDING"), dict(owner_name=None),
    dict(freshness="UNKNOWN"), dict(freshness="STALE"), dict(health_status="REFRESH_FAILED"),
    dict(retrieved_utc=None), dict(due_utc=None), dict(retrieved_utc=datetime(2030, 1, 1)),
    dict(due_utc=datetime(2026, 12, 26))])
def test_missing_evidence_blocks_clearance(selection, changes):
    now, snapshot, row = selection
    assert assess(snapshot, [row], now)["ready"]
    result = assess(snapshot, [dict(row, **changes)], now)
    assert not result["ready"] and result["blockers"] and not result["valid_until_utc"]
    assert "Example" not in json.dumps(result)


def test_snapshot_drift(selection):
    now, snapshot, row = selection
    for rows in ([], [row, row], [dict(row, parse_id=2)], [dict(row, snapshot_id=3)]):
        with pytest.raises(ValueError):
            assess(snapshot, rows, now)


@pytest.mark.parametrize("change", ["digest", "report", "model", "effort", "release", "missing", "expired"])
def test_runtime_requires_matching_proof(tmp_path, monkeypatch, change):
    rid = "r20261226-0000000000"
    settings = NS(build_dir=tmp_path, claude_model="m", claude_provider="p")
    rel = NS(release_id=rid, manifest=dict(release_id=rid, snapshot_id=4, content_digest="fixture"),
             lineage=dict(snapshot=dict(inputs={"1": {}})))
    path = tmp_path / "report.json"
    report = dict(system=dict(model="m", provider="p", effort="medium", code="builder"),
                  runtime_digest="fixture-runtime", accounting=dict(attempts=1))
    path.write_text(json.dumps(report))
    clearance = dict(ready=True, snapshot=4, selections=1, valid_until_utc="2099-01-01T00:00:00+00:00")
    with pytest.raises(ValueError):
        runtime.binding(rel, report, sha256(path), dict(clearance, ready=False))
    proof = runtime.binding(rel, report, sha256(path), clearance)
    trust = tmp_path / "trusted" / (rid + ".runtime")
    trust.parent.mkdir()
    trust.write_text(json.dumps(proof))
    monkeypatch.setattr(runtime, "fingerprint", lambda: "fixture-runtime")
    runtime.verify(settings, rel, report, path, "medium")
    if change == "digest":
        monkeypatch.setattr(runtime, "fingerprint", lambda: "other")
    elif change == "report":
        path.write_text("{}")
    elif change == "model":
        settings.claude_model = "other"
    elif change == "release":
        rel.manifest["content_digest"] = "other"
    elif change == "missing":
        trust.unlink()
    elif change == "expired":
        trust.write_text(json.dumps(dict(proof, valid_until="2020-01-01T00:00:00+00:00")))
    with pytest.raises((ValueError, FileNotFoundError)):
        runtime.verify(settings, rel, report, path, "high" if change == "effort" else "medium")


def test_runtime_identity_covers_code_static_assets_and_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime, "version", lambda _: "1")
    lock = tmp_path / runtime.LOCK
    lock.parent.mkdir()
    lock.write_text("example==1")
    for p in runtime.files(tmp_path) + [tmp_path / "rag/example.py"]:
        if p != lock:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("fixture")
    original = runtime.fingerprint(tmp_path)
    for p in (tmp_path / "rag/example.py", tmp_path / "rag/serve/static/app.js"):
        p.write_text("changed")
        assert runtime.fingerprint(tmp_path) != original
        p.write_text("fixture")
    lock.write_text("example==2")
    with pytest.raises(ValueError, match="dependency drift"):
        runtime.fingerprint(tmp_path)
