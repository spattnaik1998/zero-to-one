"""Synthetic checks only. Private audit evidence stays outside the checkout."""
import pytest

from tools import research_audit as audit


def test_field_paths_and_stamps(tmp_path):
    a, b = [tmp_path / part / "h8.json" for part in ("a", "b")]
    for p, v in ((a, 1), (b, 2)):
        p.parent.mkdir()
        p.write_text('{"a":[{"score":%d}],"_provenance":{"time":%d}}' % (v, v))
    assert audit.differences(a, b) == [("h8.json.a[0].score", "1", "2")]
    b.write_text('{"a":[]}')
    with pytest.raises(ValueError):
        audit.differences(a, b)


@pytest.mark.parametrize("invalid", ["new\n1\n", "x\n", "x\n1,2\n"])
def test_csv_shape(tmp_path, invalid):
    a, b = tmp_path / "a.csv", tmp_path / "b.csv"
    a.write_text("x\n1\n")
    b.write_text(invalid)
    with pytest.raises(ValueError):
        audit.differences(a, b)


def test_exception_value_drift(tmp_path, monkeypatch):
    monkeypatch.setattr(audit, "ROOT", tmp_path)
    monkeypatch.setattr(audit, "OUT", tmp_path / "replay")
    monkeypatch.setattr(audit, "read", lambda _: {"artifacts": {"table.csv": {"publication": "changed"}}})
    for location in ("output", "replay", "docs"):
        (tmp_path / location).mkdir()
    (tmp_path / "output/table.csv").write_text("x\n" + "1\n" * 163)
    replay = tmp_path / "replay/table.csv"
    replay.write_text("x\n" + "2\n" * 163)
    (tmp_path / "docs/retention-differences.csv").write_text(
        "field,old,new\n" + "".join(f"table.csv row {n} x,1,2\n" for n in range(2, 165)))
    assert audit.exceptions()["fields"] == {"table": 163}
    replay.write_text("x\n3\n" + "2\n" * 162)
    with pytest.raises(ValueError, match="Changed exceptions"):
        audit.exceptions()


def test_reject_changed_trial(tmp_path, monkeypatch):
    monkeypatch.setattr(audit, "REL", tmp_path)
    (tmp_path / "manifest.json").write_text("{}")
    with pytest.raises(ValueError, match="manifest drift"):
        audit.citations()
