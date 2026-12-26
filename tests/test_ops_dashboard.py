import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

import chat_support
from browser import Browser, find_browser
from chat_support import Http
from tools import ops_dashboard as ops


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setattr(chat_support, "listen", lambda client, auth, port:
                        ops.listen(lambda: ops.collect(tmp_path), auth, port))
    with chat_support.serving(SimpleNamespace(close=lambda: None), users=("analyst", "operator")) as pair:
        yield pair


def test_access_and_logout(site):
    port, auth = site
    http = Http(port)
    assert http.get("/api/report")[0] == 401
    http.sign_in(auth.codes["analyst"])
    assert http.get("/api/report")[0] == 403
    http.sign_in(auth.codes["operator"])
    assert http.get("/api/report", headers={"Host": "example.invalid"})[0] == 403
    status, headers, data = http.get("/api/report")
    assert status == 200 and headers["Cache-Control"] == "no-store"
    assert all(s["label"] == "Unavailable" and not s["rows"] for s in data["sections"])
    http.post("/api/sign-out")
    assert http.get("/api/report")[0] == 401


def test_partial_and_stale(tmp_path):
    folder = tmp_path / "o01"
    folder.mkdir()
    (folder / "summary.csv").write_text("active_id,selected,checked_utc\n4,1,2026-01-01 12:00:00\n")
    detail = folder / "detail.csv"
    detail.write_text("requested_id,snapshot_id,quality_status,freshness,last_attempt_state,owner_name\n"
                      "1,4,PASS,UNKNOWN,failed,PRIVATE\n")
    now = datetime(2026, 1, 3, tzinfo=timezone.utc)
    data = ops.collect(tmp_path, now=now)
    assert "PRIVATE" not in json.dumps(data)
    assert len(data["sections"][0]["alerts"]) == 3
    detail.write_text(detail.read_text().replace("1,4,", "1,3,"))
    assert ops.collect(tmp_path, now=now)["sections"][0]["label"] == "Unavailable"


def test_sql_error_does_not_return_cached_health_or_error(tmp_path, monkeypatch):
    def fail():
        raise RuntimeError("PRIVATE")
    monkeypatch.setattr(ops, "sql_health", fail)
    report = ops.collect(tmp_path, live=True)
    assert report["sections"][0]["label"] == "Unavailable"
    assert "PRIVATE" not in json.dumps(report)


def test_redact_issue_details(tmp_path):
    root = tmp_path / "o03/final"
    root.mkdir(parents=True)
    data = dict(simulation=True, sponsor_approval=False, weeks=[],
                issues=[dict(priority="P0", status="open", description="PRIVATE")])
    (root / "review.json").write_text(json.dumps(data))
    label, rows, alerts = ops.pilot(tmp_path)
    assert "simulated" in label and rows[-1][-1] == 1 and alerts
    assert "PRIVATE" not in json.dumps(ops.collect(tmp_path))
    data["simulation"] = False
    (root / "review.json").write_text(json.dumps(data))
    assert ops.collect(tmp_path)["sections"][-1]["label"] == "Unavailable"


@pytest.mark.parametrize("value", [-1, float("nan"), float("inf"), True, "PRIVATE"])
def test_invalid_metric(value):
    with pytest.raises(ValueError):
        ops.number(value)


@pytest.mark.skipif(not find_browser(), reason="Browser unavailable")
def test_dashboard_browser(site, tmp_path, monkeypatch):
    port, auth = site
    monkeypatch.setattr(ops, "audit", lambda b: ("Verified", [["Records", 3]], []))
    browser = Browser(find_browser(), tmp_path / "profile")
    try:
        browser.resize(360, 800)
        browser.goto(f"http://127.0.0.1:{port}/#code={auth.codes['operator']}")
        browser.wait("document.querySelectorAll('article').length === 7")
        assert browser.js("location.hash === '' && document.documentElement.scrollWidth <= 360")
        browser.js("document.querySelector('#issues').focus()")
        browser.press_enter()
        browser.wait("document.querySelectorAll('article:not([hidden])').length === 6")
        browser.resize(1280, 880)
        browser.js("document.querySelector('#refresh').click()")
        browser.wait("document.querySelectorAll('article').length === 7")
        browser.js("document.querySelector('#logout').click()")
        browser.wait("document.querySelector('#status').textContent === 'Signed out.'")
        assert browser.js("document.querySelectorAll('article').length === 0")
        assert not browser.problems
    finally:
        browser.close()
