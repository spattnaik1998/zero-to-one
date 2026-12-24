import hashlib

import pytest

from tools import handover as h


def selections():
    columns = [{"TABLE_SCHEMA": "raw", "TABLE_NAME": str(i % 12)} for i in range(520)]
    rows = [dict(requested_id=i, destination=str(i % 12), provider=str(i % 14))
            for i in range(356)]
    baseline = [{k: str(v) for k, v in row.items()} for row in rows]
    return columns, rows, baseline


def test_inventory():
    counts = h.inventory(*selections())
    assert len(counts) == 14 and sum(counts.values()) == 356


@pytest.mark.parametrize("fault", ["missing", "duplicate", "drift", "table", "catalog"])
def test_inventory_failure(fault):
    columns, rows, baseline = selections()
    if fault == "missing":
        rows.pop()
    elif fault == "duplicate":
        rows[1] = rows[0]
    elif fault == "drift":
        rows[0]["provider"] = "unknown"
    elif fault == "table":
        rows[0]["destination"] = baseline[0]["destination"] = "unknown"
    else:
        columns.pop()
    with pytest.raises(ValueError):
        h.inventory(columns, rows, baseline)


def test_register():
    counts = h.inventory(*selections())
    entries = h.gaps(counts)
    assert len(entries) == 23
    assert {r["source"]: r["datasets"] for r in entries if r["source"]} == counts
    assert all(r["status"] == "PENDING" and not any(r[k] for k in
               ("owner", "contact", "approver", "decision_date", "due_date")) for r in entries)
    counts.pop("1")
    with pytest.raises(ValueError):
        h.gaps(counts)


def test_evidence(tmp_path):
    path = tmp_path / "restore.log"
    path.write_bytes(b"verified")
    digest = hashlib.sha256(b"verified").hexdigest()
    assert h.checked(path, digest) == b"verified"
    path.write_bytes(b"altered")
    with pytest.raises(ValueError):
        h.checked(path, digest)


def test_links(tmp_path, monkeypatch):
    monkeypatch.setattr(h, "ROOT", tmp_path)
    guide = tmp_path / "guide.md"
    guide.write_text("[runbook](runbook.md)")
    with pytest.raises(ValueError):
        h.links(guide)
    (tmp_path / "runbook.md").write_text("Keep closed")
    assert h.links(guide) == 1


def test_pointer(tmp_path, monkeypatch):
    monkeypatch.setattr(h, "BUILD", tmp_path)
    (tmp_path / "releases").mkdir()
    pointer = tmp_path / "releases/CURRENT"
    pointer.write_text("unexpected")
    with pytest.raises(ValueError, match="Active release changed"):
        h.rehearse(tmp_path)
    assert pointer.read_text() == "unexpected"


def test_rehearsal_keeps_access_closed(tmp_path, monkeypatch):
    import json

    monkeypatch.setattr(h, "ROOT", tmp_path)
    monkeypatch.setattr(h, "BUILD", tmp_path)
    monkeypatch.setattr(h, "recovery", lambda: h.RELEASE)
    (tmp_path / "releases").mkdir()
    pointer = tmp_path / "releases/CURRENT"
    pointer.write_text(h.ACTIVE)
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools/HANDOVER.md.in").write_text("[register](register.csv)")
    h.write_csv(tmp_path / "datasets.csv", selections()[1])
    h.rehearse(tmp_path)
    report = json.loads((tmp_path / "checks.json").read_text())
    assert report["deployment"] == "HOLD" and report["rollback"] == "KEEP CLOSED"
    assert report["pending"] == 23 and pointer.read_text() == h.ACTIVE
