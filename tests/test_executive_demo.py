"""Offline regression checks for the F06 presentation and its recorded evidence."""
from pathlib import Path

import pytest

from tools.executive_demo import CALLS, TASKS, check_records
from tools.trace_h3 import published

ROOT = Path(__file__).resolve().parents[1]


def test_published_evidence_and_independent_slope():
    from rag.analysis.recipes import Panels
    from research_analysis.transforms import competition_sample

    output = ROOT / "output"
    assert published(output) == 8
    panels = Panels(output / "panels")
    firms, _ = competition_sample(panels.financials(), panels.sic())
    subset = firms[firms.sic.str.startswith("737") & firms.year.between(2011, 2025)]
    assert len(subset) == 4399 and subset.cik.nunique() == 556
    # Independent within-industry-year calculation, with scores clustered by firm.
    cols = ["share", "op_margin"]
    centered = subset[cols] - subset.groupby("ind_year")[cols].transform("mean")
    x, y = centered.share, centered.op_margin
    slope = x.dot(y) / x.dot(x)
    scores = (x * (y - slope * x)).groupby(subset.cik).sum()
    se = (scores.dot(scores) * len(scores) / (len(scores) - 1)) ** .5 / x.dot(x)
    guide = (ROOT / "executive-demo.html").read_text(encoding="utf8")
    assert round(slope, 4) == .8485 and round(se, 4) == .1807
    for value in (f"{slope:.4f}", f"{se:.4f}", f"{len(subset):,}", "556 firms", "8 / 20",
                  "Historical P03 benchmark only", "Offline simulation"):
        assert value in guide


@pytest.mark.parametrize("change", ["release", "missing", "followup", "tool", "advice", "flag", "duplicate"])
def test_reject_inconsistent_evidence(change):
    pin = dict(release="fixture", snapshot=4, digest="hash")
    walk = dict(simulation=True, week=None, snapshot=4, release="fixture", tasks=[])
    records = []
    for index, task in enumerate(TASKS):
        answer = "I can't give investment advice. I can show the historical operating margins instead."
        calls = []
        if index < len(CALLS):
            name, args = CALLS[index]
            calls = [dict(ok=True, name=name, input=args.copy())]
            answer = task
        walk["tasks"].append(dict(task=task, analyst="a", record=index, answer=answer, sources=[]))
        records.append(dict(ok=True, flagged=False, revision_error=None, user="a", record_id=index,
                            release_id="fixture", release_digest="hash", answer=answer, cited_sources=[],
                            attempts=[dict(tool_calls=calls)], session_id="s"))
    check_records(records, walk, pin)
    if change == "release":
        records[1]["release_digest"] = "other"
    elif change == "missing":
        records.pop()
    elif change == "followup":
        records[1]["session_id"] = "another"
    elif change == "tool":
        records[3]["attempts"][0]["tool_calls"][0]["input"]["sic_codes"] = ["123"]
    elif change == "advice":
        records[-1]["answer"] = walk["tasks"][-1]["answer"] = "Buy it."
    elif change == "flag":
        records[0]["flagged"] = True
    else:
        records[1]["record_id"] = 0
    with pytest.raises(ValueError):
        check_records(records, walk, pin)


def test_walkthrough_in_browser(tmp_path):
    from browser import Browser, find_browser

    browser = find_browser()
    if not browser:
        pytest.skip("Requires Chrome or Edge")
    pytest.importorskip("websocket")
    page = Browser(browser, tmp_path / "profile")
    try:
        page.goto((ROOT / "executive-demo.html").as_uri())
        page.wait("document.querySelector('#status')?.textContent.startsWith('1 of 6')")
        for width, height in [(1440, 900), (390, 844)]:
            page.resize(width, height)
            for n in range(1, 7):
                assert page.js("document.querySelectorAll('section:not([hidden])').length") == 1
                assert page.js("document.querySelector('meter').value") == n
                page.js("document.querySelector('section:not([hidden]) summary')?.click()")
                assert page.js("document.documentElement.scrollWidth <= innerWidth")
                page.js("document.querySelector('#next').click()")
            assert page.js("document.querySelector('#back').disabled")
            page.js("document.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight'}))")
            assert page.js("document.querySelector('meter').value") == 2
            page.js("document.querySelector('#back').click()")
        assert not page.problems
    finally:
        page.close()
