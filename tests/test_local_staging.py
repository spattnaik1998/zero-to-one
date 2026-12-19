import hashlib
import json
from pathlib import Path
import zipfile

import pytest

from tools.pilot import Pilot
from tools.stage_eval import extract
from tools.stage_ops import alerts, verify_pair
from tools.stage_smoke import DrillIdentity

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def pilot():
    return Pilot.model_validate_json((ROOT / "tools/pilot.example.json").read_bytes())


@pytest.mark.parametrize("signal,change", [
    ("freshness", {"freshness": "UNKNOWN"}),
    ("freshness", {"freshness": "STALE"}),
    ("failed_load", {"failed": 1}),
    ("promotion_blocked", {"approved": False}),
    ("lookup_latency", {"lookup_ms": 20001}),
    ("spending", {"spent": 8000}),
    ("worker_saturation", {"saturated": True}),
    ("audit_integrity", {"audit_ok": False}),
])
def test_alert_isolation(pilot, signal, change):
    healthy = dict(freshness="FRESH", failed=0, approved=True, lookup_ms=20000, spent=0,
                   saturated=False, audit_ok=True)
    assert alerts(pilot, **healthy) == []
    assert alerts(pilot, **(healthy | change)) == [signal]
    assert alerts(pilot, **healthy) == []


def test_identity_rechecks_role_and_expiry(pilot):
    clock = [0]
    identity = DrillIdentity(pilot, lambda: clock[0])
    analyst = pilot.access.analysts[0]
    codes = identity.auth.codes
    assert identity.sign_in("untrusted") is None
    assert identity.sign_in(codes[pilot.access.operators[0]]) is None
    token, user = identity.sign_in(codes[analyst])
    assert identity.user(token) == user == analyst
    identity.claims[analyst].append(pilot.access.operator_group)
    assert identity.user(token) is None
    identity.claims[analyst].pop()
    clock[0] += 60 * pilot.hosting.session_minutes
    assert identity.user(token) is None
    identity.enabled = False
    assert identity.sign_in(codes[analyst]) is None


def test_restored_code_must_match(tmp_path):
    archive = tmp_path / "app.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("worker.py", b"original")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    path = tmp_path / "worker.py"
    path.write_bytes(b"original")
    assert verify_pair(archive, digest, [tmp_path]) == 1
    with pytest.raises(ValueError, match="archive"):
        verify_pair(archive, "0" * 64, [tmp_path])
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="member"):
        verify_pair(archive, digest, [tmp_path])


def test_simulator_only_quotes_retrieved_text():
    items = [dict(type="search_result", title=text, content=[dict(text=text)], source=source)
             for source, text in [("a", "Market share"), ("b", "Labour productivity")]]
    assert extract("How did labour productivity change?", items) == ("Labour productivity", ["b"])
    assert extract("What happened?", [dict(type="text")]) == ("No matching evidence.", [])
