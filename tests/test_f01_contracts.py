"""F01 independent regression checks. Never call a model."""
import json

import pytest

from rag.agent.orchestrator import FULL_CHAPTER, published_cohort
from rag.eval import meter, run
from rag.sources import sha256
from tools.audit_full import check_ledger


@pytest.mark.parametrize("side", ["B0", "B1"])
@pytest.mark.parametrize("changes", [dict(ok=False), dict(answer="  "), dict(error="timeout"),
                                     dict(revision_error="failed"),
                                     dict(checks=[dict(check="answer completed", ok=False)])])
def test_completion(side, changes):
    row = run.Result("x", "numeric", "question", side, ok=True, answer="Wrong answer")
    assert run._all_answered(run.metrics([row])) and not row.passed
    vars(row).update(changes)
    metrics = run.metrics([row])
    assert metrics["answered"] == 0 and not run._all_answered(metrics)


def journal(path, events):
    rows = [dict(event="start", request=0, nano_usd=30, provider=None)]
    rows.extend(dict(event=e, request=n, nano_usd=v, provider=p) for e, n, v, p in events)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))


@pytest.mark.parametrize("events", [
    [("reserve", 2, 22, "openai")], [("settled", 1, 23, "anthropic")],
    [("settled", 1, 1, "openai")], [("rejected", 1, 1, "anthropic")],
    [("settled", 2, 0, "anthropic")], [("reserve", 2, 1, "unknown")],
    [("unresolved", 1, 22, "anthropic"), ("reserve", 2, 1, "openai")],
    [("settled", 1, 21, "anthropic"), ("reserve", 2, 10, "openai")],
])
def test_ledger_blocks_invalid_transitions(tmp_path, events):
    path = tmp_path / "ledger"
    journal(path, [("reserve", 1, 22, "anthropic"), *events])
    with pytest.raises(ValueError):
        meter.reconcile(path)


def test_cli_ledgers_independent(tmp_path):
    for token in ("a", "b"):
        path = tmp_path / ("usage-" + token * 32 + ".jsonl")
        journal(path, [("reserve", 1, 22, "anthropic"), ("reserve", 2, 8, "openai"),
                       ("settled", 2, 2, "openai"), ("settled", 1, 15, "anthropic")])
        assert meter.reconcile(path)["peak_usd"] == 30e-9
        usage = dict(ledger=path.name, ledger_sha256=sha256(path), spent_usd=17e-9,
                     attempts=2, stopped=None, unresolved_usd=0)
        report = dict(accounting=usage, max_cost_usd=30e-9, spent_usd=17e-9, stopped=None)
        check_ledger(tmp_path, report, 30e-9)
        path.write_bytes(path.read_bytes() + b" ")
        with pytest.raises(ValueError, match="digest"):
            check_ledger(tmp_path, report, 30e-9)
        usage["ledger"] = "../" + path.name
        with pytest.raises(ValueError, match="name"):
            check_ledger(tmp_path, report, 30e-9)


def test_intent():
    assert not FULL_CHAPTER.match("Provide the full chapter summary for chapter 3 in three sentences.")
    assert not FULL_CHAPTER.match("Give me the complete chapter 2 overview.")
    assert FULL_CHAPTER.match("Quote the full text of chapter 3.")
    assert FULL_CHAPTER.match("Please provide chapter 3 verbatim.")
    assert published_cohort("What share of the 2014 top 10 were still in the top 10 five years later?") == (10, 2014)
    assert published_cohort("What fraction of the 2017 top 20 firms remained in the top 20 5 years later?") == (20, 2017)
    for change in ("10", "25"):
        assert not published_cohort(f"What share of the 2018 top 20 were still in the top {change} 5 years later?")
    assert not published_cohort("What share of the 2014 top 10 were still in the top 10 7 years later?")
