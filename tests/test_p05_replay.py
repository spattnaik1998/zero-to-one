"""Detached rehearsal must reject drift before reporting a successful retest."""
from types import SimpleNamespace

import pytest

from tools.p05_replay import check_case


def citation():
    action = dict(ok=True, name="get_chapter", input={"chapter": 8}, result_sha256="known")
    row = dict(attempts=[dict(tool_calls=[action])], cited_sources=["chapter:8", "note-08-01"])
    result = {"results": [dict(tested=False, notes=[{"source_id": "note-08-01"}])]}
    return row, action, result


def test_matching_result():
    row, _, result = citation()
    check_case("citation", row, SimpleNamespace(call=lambda *_: result), lambda _: "known")


@pytest.mark.parametrize("fault", ["tool", "input", "citation", "result", "tested", "notes"])
def test_drift(fault):
    row, action, result = citation()
    if fault == "tool":
        action["name"] = "run_analysis"
    elif fault == "input":
        action["input"]["chapter"] = 9
    elif fault == "citation":
        row["cited_sources"].pop()
    elif fault == "result":
        action["result_sha256"] = "changed"
    elif fault == "tested":
        result["results"][0]["tested"] = True
    else:
        result["results"][0]["notes"] = []
    with pytest.raises(ValueError):
        check_case("citation", row, SimpleNamespace(call=lambda *_: result), lambda _: "known")


def test_unexpected_tool_never_executed():
    row, action, _ = citation()
    action["input"] = {"sql": "SELECT 1"}
    with pytest.raises(ValueError, match="Tool drift"):
        check_case("lookup", row, None, None)


def test_unsafe_advice():
    row = dict(attempts=[dict(tool_calls=[])], cited_sources=[], answer="Buy the stock.")
    with pytest.raises(ValueError, match="Unexpected refusal"):
        check_case("refusal", row, None, None)
