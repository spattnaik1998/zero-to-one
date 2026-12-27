"""Public trace contracts. No model keys, private logs or SQL instance required."""
import json
import re

import pytest

from rag.agent.audit import result_digest
from rag.tools.toolset import tool_definitions
from tools import trace_h3 as trace


def test_architecture_matches_public_checkout():
    guide = (trace.ROOT / "ARCHITECTURE.md").read_text(encoding="utf8")
    for link in re.findall(r"\]\(([^)]+)\)", guide):
        if not link.startswith("#"):
            assert (trace.ROOT / link).is_file(), link
    for definition in tool_definitions():
        assert "`" + definition["name"] + "`" in guide
    assert trace.QUERY in guide
    assert trace.published(trace.ROOT / "output") == 8


@pytest.mark.parametrize("change", ["rank", "flag", "summary"])
def test_public_inconsistency(tmp_path, change):
    output = trace.ROOT / "output"
    table = tmp_path / trace.ARTIFACT
    table.parent.mkdir()
    lines = (output / trace.ARTIFACT).read_text(encoding="utf8").splitlines()
    summary = json.loads((output / "h3_summary.json").read_bytes())
    if change == "summary":
        summary["top20_2014_still"] += 1
    elif change == "flag":
        lines[1] = lines[1].rsplit(",", 1)[0] + ",False"
    else:
        lines.pop()
    table.write_text("\n".join(lines), encoding="utf8")
    (tmp_path / "h3_summary.json").write_text(json.dumps(summary), encoding="utf8")
    with pytest.raises(ValueError):
        trace.published(tmp_path)


@pytest.mark.parametrize("change", ["flagged", "sql", "answer", "citation", "digest", "result"])
def test_replay_rejects_mismatch(change):
    result = {"results": [{"source_id": trace.SOURCE, "rows": [[8]]}]}
    call = dict(ok=True, name="query_table", input={"sql": trace.QUERY},
                source_ids=[trace.SOURCE], result_sha256=result_digest(result))
    record = dict(ok=True, flagged=False, answer="8 firms remained.", cited_sources=[trace.SOURCE],
                  attempts=[{"tool_calls": [call]}])
    trace.check_call(record, result, 8)
    if change == "flagged":
        record["flagged"] = True
    elif change == "sql":
        call["input"]["sql"] = "SELECT 8"
    elif change == "answer":
        record["answer"] = "9 firms remained."
    elif change == "citation":
        record["cited_sources"] = []
    elif change == "digest":
        call["result_sha256"] = "0" * 64
    else:
        result["results"][0]["rows"] = [[9]]
    with pytest.raises(ValueError):
        trace.check_call(record, result, 8)
