"""Frozen published artifacts. Updating the fixture requires research review."""
import hashlib
import json
import shutil
from pathlib import Path

import pytest

from rag.config import ROOT
from rag.ingest.registry import read_report
from rag.release import check_panels

BASELINE = json.loads(Path(__file__).with_name("retention_baseline.json").read_text())
OUTPUT = ROOT / "output"


def digest(path):
    data = path.read_bytes()
    if path.suffix in {".csv", ".json"}:
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize("n", range(1, 9))
def test_published_hypothesis(n):
    verdicts = read_report(ROOT / "findings_report.py")["verdicts"]
    assert verdicts[n] == BASELINE["verdicts"][str(n)]
    files = BASELINE["files"]
    assert f"h{n}_summary.json" in files
    for folder in ("tables", "figures"):
        assert any(name.startswith(f"{folder}/h{n}") for name in files)
    for name, expected in files.items():
        if Path(name).name.startswith(f"h{n}"):
            assert digest(OUTPUT / name) == expected, name


def test_output_inventory_and_shared_artifacts():
    files = BASELINE["files"]
    actual = {p.relative_to(OUTPUT).as_posix() for p in OUTPUT.rglob("*") if p.is_file()}
    assert actual == set(files)
    for name in files:
        if not Path(name).name.startswith("h"):
            assert digest(OUTPUT / name) == files[name], name


def test_panel_cannot_be_removed_from_both_disk_and_manifest(tmp_path):
    folder = tmp_path / "output" / "panels"
    shutil.copytree(OUTPUT / "panels", folder)
    path = folder / "manifest.json"
    manifest = json.loads(path.read_text())
    omitted = "sic_codes.csv.gz"
    del manifest["files"][omitted]
    (folder / omitted).unlink()
    path.write_text(json.dumps(manifest))
    check = check_panels(tmp_path)
    assert not check.ok and omitted in check.detail
