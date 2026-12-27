"""Offline P03 evidence checks using synthetic answers."""
import pytest

from tools.audit_full import accounting, paired
from rag.eval import golden, run


@pytest.fixture
def evidence():
    items = [dict(id=i.id, category=i.category, question=i.question) for i in golden.ITEMS]
    report = dict(items_run=len(items), authorization=[dict(refused=True)], thresholds=run.THRESHOLDS)
    rows = []
    for name in ("B1", "B0"):
        results = [run.Result(**i, system=name, ok=True, answer="A complete but incorrect answer.") for i in items]
        report[name] = run.metrics(results)
        rows.extend(vars(r) for r in results)
    report["decision"] = run.decide(report["B1"], report["authorization"], report["B0"], True)
    return report, items, rows


def test_complete_failed_run_can_be_audited(evidence):
    failed, incomplete = paired(*evidence)
    assert incomplete == {"B0": [], "B1": []}
    assert failed["B1"] == failed["B0"] == [i.id for i in golden.ITEMS]
    assert not evidence[0]["decision"]["passed"]


@pytest.mark.parametrize("issue", ["duplicate", "missing", "question", "metric", "decision", "system"])
def test_invalid_pairs(evidence, issue):
    report, items, rows = evidence
    if issue == "duplicate":
        rows[-1] = rows[-2]
    elif issue == "missing":
        rows.pop()
    elif issue == "question":
        rows[-1]["question"] += "?"
    elif issue == "metric":
        rows[0]["passed"] = True
    elif issue == "decision":
        report["decision"]["passed"] = True
    else:
        rows[-1]["system"] = "B2"
    with pytest.raises(ValueError):
        paired(report, items, rows)


@pytest.mark.parametrize("change", [dict(pending=[1]), dict(spent_usd=3), dict(limit_usd=41),
                                    dict(unresolved_usd=1), dict(attempts=2)])
def test_ledger(change):
    usage = dict(spent_usd=2, unresolved_usd=0, attempts=1, stopped=False)
    report = dict(accounting=usage, stopped=False, spent_usd=2, max_cost_usd=40)
    ledger = dict(usage, pending=[], limit_usd=40)
    accounting(report, ledger)
    with pytest.raises(ValueError):
        accounting(report, {**ledger, **change})


def test_fresh_budget_is_independent_of_report_and_ledger():
    usage = dict(spent_usd=30, unresolved_usd=0, attempts=1, stopped=False)
    report = dict(accounting=usage, stopped=False, spent_usd=30, max_cost_usd=30)
    ledger = dict(usage, pending=[], limit_usd=30)
    accounting(report, ledger, 30)
    with pytest.raises(ValueError):
        accounting(report, ledger, 40)
    with pytest.raises(ValueError):
        accounting(dict(report, max_cost_usd=40), dict(ledger, limit_usd=40), 30)
    usage["spent_usd"] = 30.01
    with pytest.raises(ValueError):
        accounting(dict(report, spent_usd=30.01), dict(ledger, spent_usd=30.01), 30)
