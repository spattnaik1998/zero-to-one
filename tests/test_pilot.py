import json
from pathlib import Path
import subprocess
import sys

import pytest
from pydantic import ValidationError
from tools.pilot import Pilot, unique

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def config():
    return json.loads((ROOT / "tools/pilot.example.json").read_bytes())


@pytest.mark.parametrize("section,key,value", [
    ("chat", "endpoint", "https://api.anthropic.com.other.invalid"),
    ("embeddings", "endpoint", "http://api.openai.com"),
    ("embeddings", "retention_days", -1),
    ("chat", "retention_days", True),
    ("chat", "terms_ref", ""),
    ("chat", "api_key", "never-print"),
    ("embeddings", "region", ""),
    ("chat", "model", "text-embedding-3-small"),
])
def test_provider(config, section, key, value):
    config["providers"][section][key] = value
    with pytest.raises(ValidationError):
        Pilot.model_validate(config)


@pytest.mark.parametrize("phase,cap", [("evaluation", 10000), ("pilot", 50000)])
def test_budget(config, phase, cap):
    b = Pilot.model_validate(config).budget
    assert b.check(phase, 0, 1) == "allow"
    assert b.check(phase, cap * 8 // 10 - 1, 1) == "warn"
    assert b.check(phase, cap - 1, 1) == "warn"
    assert b.check(phase, cap, 1) == "deny"
    for invalid in [-1, True, 1.1]:
        with pytest.raises(ValueError):
            b.check(phase, 0, invalid)
    config["budget"][phase + "_usd_cents"] = 0
    with pytest.raises(ValidationError):
        Pilot.model_validate(config)


@pytest.mark.parametrize("size", [9, 10, 20, 21])
def test_access_roster(config, size):
    config["access"]["analysts"] = [str(n) for n in range(size)]
    if size in (10, 20):
        assert len(Pilot.model_validate(config).access.analysts) == size
    else:
        with pytest.raises(ValidationError):
            Pilot.model_validate(config)


def test_access_roles(config):
    a = Pilot.model_validate(config).access
    for person in a.analysts:
        assert a.role(person, [a.analyst_group]) == "analyst"
        for bad in [[], None, a.analyst_group, [a.operator_group], [a.analyst_group, a.operator_group]]:
            assert a.role(person, bad) is None
    assert a.role("unknown", [a.analyst_group]) is None
    assert a.role(a.operators[0], [a.operator_group]) == "operator"
    assert a.role(a.operators[0], [a.analyst_group]) is None


@pytest.mark.parametrize("key,value", [("operators", ["demo-ops", "DEMO-1"]),
                                       ("operator_group", "EXAMPLE-ANALYSTS")])
def test_access_conflicts(config, key, value):
    config["access"][key] = value
    with pytest.raises(ValidationError):
        Pilot.model_validate(config)


@pytest.mark.parametrize("key,value", [
    ("pilot_days", 7), ("operator", "unknown"), ("escalation", "demo-ops"),
    ("lookup_p95_ms", 7999), ("multitool_p95_ms", 24999), ("audit_retention_days", 0),
    ("task_success_min_percent", 101), ("adoption_min_percent", 0), ("incorrect_citations_max_percent", -1),
])
def test_operations(config, key, value):
    config["operations"][key] = value
    with pytest.raises(ValidationError):
        Pilot.model_validate(config)


@pytest.mark.parametrize("key,value", [
    ("origin", "http://staging.invalid"), ("issuer", "https://user:secret@id.invalid"),
    ("issuer", "https://id.invalid/?token=invalid"), ("session_minutes", 0), ("client_id", ""),
    ("audit_mount", "/srv/releases/log"), ("audit_mount", "/srv"), ("release_mount", "/srv/../audit"),
    ("client_secret", "never-print"),
])
def test_hosting(config, key, value):
    config["hosting"][key] = value
    with pytest.raises(ValidationError):
        Pilot.model_validate(config)


def test_review(config):
    result = Pilot.model_validate(config).report()
    assert not any(result[k + "_allowed"] for k in ("live_calls", "deployment", "enrollment"))
    assert set(result["pending"]) == {"platform", "operations", "product"}
    assert result["budget_at_cap"] == {"evaluation": "deny", "pilot": "deny"}
    assert result["oidc"]["redirect_uri"] == "https://pilot.example.invalid/oidc/callback"
    assert "demo-" not in json.dumps(result)
    config["budget"]["pilot_usd_cents"] += 1
    assert Pilot.model_validate(config).report()["configuration_sha256"] != result["configuration_sha256"]
    config["mode"] = "live"
    with pytest.raises(ValidationError):
        Pilot.model_validate(config)
    with pytest.raises(ValueError):
        json.loads('{"mode":"live","mode":"simulation"}', object_pairs_hook=unique)


def test_review_cli(config, tmp_path):
    path = tmp_path / "pilot.json"
    cmd = [sys.executable, str(ROOT / "tools/pilot.py"), str(path)]
    path.write_text(json.dumps(config))
    run = subprocess.run(cmd, capture_output=True, text=True, check=True)
    assert json.loads(run.stdout) == Pilot.model_validate(config).report()
    config["hosting"]["client_secret"] = "never-print"
    path.write_text(json.dumps(config))
    failure = subprocess.run(cmd, capture_output=True, text=True)
    assert failure.returncode and not failure.stdout and "never-print" not in failure.stderr
