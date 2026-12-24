"""Simulation-only feedback, issue routing, scorecard and browser checks."""
import json

import pytest
from pydantic import ValidationError

from tools.pilot_review import Answer, Form, IDS, ROSTER, build, demo, read_form, review

RELEASE = "r20261219-5832d88195"
WALK = {"simulation": True, "release": RELEASE, "tasks": [
    {"task": k, "answer": "Scripted answer", "sources": ["table:demo"], "evidence": "</script><b>fixture</b>"}
    for k in IDS]}


def form(**updates):
    data = next(demo(RELEASE)).model_dump()
    return Form.model_validate(data | updates)


@pytest.mark.parametrize("change", [
    {"analyst": "demo-ops"}, {"analyst": "unknown"}, {"week": 3}, {"simulation": False},
    {"answers": {}}, {"password": "unexpected"}, {"week": True},
])
def test_roster_and_scope(change):
    with pytest.raises(ValidationError):
        form(**change)


@pytest.mark.parametrize("change", [
    {"checked": 1, "wrong": 2}, {"seconds": -1}, {"seconds": float("nan")},
    {"record": "private text"}, {"issue": "unrecognized"}, {"checked": True},
    {"outcome": "skipped", "checked": 1}, {"outcome": "missing", "issue": "audit"},
])
def test_bad_feedback(change):
    with pytest.raises(ValidationError):
        Answer.model_validate({"outcome": "pass"} | change)


def test_no_duplicate_or_mixed_input(tmp_path):
    with pytest.raises(ValueError):
        review([form(), form()], RELEASE)
    with pytest.raises(ValueError):
        review([form(release="r20261219-0000000000")], RELEASE)
    path = tmp_path / "duplicate.json"
    path.write_text('{"week":1,"week":2}')
    with pytest.raises(ValueError, match="Duplicate JSON"):
        read_form(path)


def test_missing_is_not_failure():
    blank = form(answers={k: {} for k in IDS})
    for week in review([blank], RELEASE)["weeks"]:
        assert week["missing"] == len(IDS)*len(ROSTER)
        assert week["success"]["percent"] is week["incorrect"]["percent"] is None
        assert week["adoption"]["n"] == 0 and week["median_seconds"] is None


def test_rates_and_time():
    a, b = review(demo(RELEASE), RELEASE)["weeks"]
    assert a["success"] == {"n": 36, "of": 38, "percent": 94.7}
    assert a["incorrect"] == {"n": 1, "of": 31, "percent": 3.2}
    assert (a["adoption"]["percent"], b["adoption"]["percent"]) == (80, 90)
    assert (a["timed"], a["median_seconds"]) == (36, 11)
    for w in (a, b):
        assert w["missing"] + w["skipped"] + w["success"]["of"] == 50


@pytest.mark.parametrize("issue,priority", [("access", "P0"), ("audit", "P0"), ("advice", "P0"),
                                            ("incorrect", "P1"), ("usability", "P2"), ("", "P1")])
def test_routes(issue, priority):
    f = form(answers={k: {} for k in IDS})
    f.answers["lookup"] = Answer(outcome="fail", issue=issue)
    row, = review([f], RELEASE)["issues"]
    assert row["priority"] == priority and row["owner"] and row["status"] == "open"


def test_replay(tmp_path):
    build(WALK, tmp_path / "kit")
    build(WALK, tmp_path / "repeat", tmp_path / "kit/samples")
    for name in ("scorecard.md", "review.json", "feedback.html"):
        assert (tmp_path / "kit" / name).read_bytes() == (tmp_path / "repeat" / name).read_bytes()
    result = json.loads((tmp_path / "kit/review.json").read_bytes())
    assert result["simulation"] and not result["sponsor_approval"]
    assert [row["priority"] for row in result["issues"]] == ["P0", "P1", "P1", "P2"]


def test_feedback_browser(tmp_path):
    from browser import Browser, find_browser
    exe = find_browser()
    if not exe:
        pytest.skip("Requires a local browser")
    build(WALK, tmp_path / "kit")
    page = Browser(exe, tmp_path / "profile")
    try:
        page.goto((tmp_path / "kit/feedback.html").as_uri())
        page.wait("document.querySelectorAll('section').length === 5")
        page.resize(375, 850)
        assert page.js("document.querySelectorAll('details').length") == len(IDS)
        page.js("document.querySelector('summary').click()")
        assert page.js("document.querySelector('details blockquote').textContent") == "</script><b>fixture</b>"
        assert page.js("document.documentElement.scrollWidth <= innerWidth")
        page.js("document.querySelector('#analyst').value='demo-1'")
        page.js("document.querySelector('[name=outcome]').value='pass'")
        page.js("document.querySelector('[name=wrong]').value='1'")
        page.js("document.querySelector('button').click()")
        assert "citation counts" in page.js("document.querySelector('output').textContent")
        page.js("document.querySelector('[name=checked]').value='2'")
        page.js("HTMLAnchorElement.prototype.click=function(){window.saved=this.href}")
        page.js("document.querySelector('button').click()")
        assert page.js("window.saved.startsWith('blob:')")
        result = Form.model_validate(page.js("collect()"))
        assert result.answers["lookup"].wrong == 1 and result.analyst == "demo-1"
        assert not page.problems
    finally:
        page.close()
