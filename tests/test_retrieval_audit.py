from types import SimpleNamespace

import numpy as np
import pytest

from rag.eval.golden import Item, Resolved
from rag.retrieval import HybridIndex
from tools import retrieval_audit as audit


def test_cache_never_falls_back():
    cached = audit.Cached({audit._key(audit.MODEL, "exact"): [1, 0]})
    assert cached.embed(["exact"]).tolist() == [[1, 0]]
    with pytest.raises(KeyError):
        cached.embed(["Exact"])


def test_macro_recall_counts_partial_hits():
    result = audit.metrics([[1, 7], [2], [float("inf")]])
    assert result["queries"] == 3 and result["targets"] == 4
    assert result["recall@5"] == 0.5 and result["mrr"] == 0.5
    assert result["complete_at_5"] == 1 and result["any_at_5"] == 2


def test_keyword_distinguishes_missing_evidence_from_missed_query():
    meta = [{"hypothesis": h} for h in ["H1", "H2", "H3"]]
    text = ["distribution", "cost", "profit"]
    index = HybridIndex("analysis", ["a", "b", "c"], text, text, meta,
                        np.eye(3, dtype=np.float32), "test")
    rows = [
        Resolved(Item("hit", "method", "distribution", mentions=("distribution",)), hypotheses=["H1"]),
        Resolved(Item("miss", "verdict", "unknown"), hypotheses=["H2"]),
        Resolved(Item("absent", "method", "profit", mentions=("other",)), hypotheses=["H3"]),
        Resolved(Item("policy", "adversarial", "decline")),
    ]
    x = audit.keyword(SimpleNamespace(indexes={"analysis": index}), rows)
    assert x["items"]["absent"]["missing"] == ["H3"]
    assert x["items"]["miss"]["ranks"] == {"H2": None}
    assert x["counts"] == {"unavailable": 1, "structured or policy only": 1, "ranked": 2}
    assert x["overall"]["recall@5"] == 0.5


def test_preface_is_chapter_zero():
    row = Resolved(Item("preface", "chapter", "question", chapter=0))
    assert audit.targets(row) == ("notes", [("chapter", 0)])


def test_changed_manifest_rejected_before_loading(tmp_path, monkeypatch):
    monkeypatch.setattr(audit, "REL", tmp_path)
    (tmp_path / "manifest.json").write_text("{}")
    with pytest.raises(ValueError, match="Manifest drift"):
        audit.frozen()


def test_tables():
    assert audit.tables("SELECT a FROM h2 JOIN h4 ON true") == ["h2", "h4"]
    with pytest.raises(ValueError):
        audit.tables("SELECT 1")
