"""Compare a scratch replay to the retained publications without rewriting either."""
import csv
import hashlib
import json
import math
import sys
from pathlib import Path

from PIL import Image
import pdfplumber

ROOT = Path(__file__).resolve().parents[1]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pdf_text(path):
    with pdfplumber.open(path) as pdf:
        return [page.extract_text() for page in pdf.pages]


def close_cell(x, y):
    if x == y:
        return True
    # Never relax integer counts, identifiers or categorical strings.
    if not all("." in v or "e" in v.lower() for v in (x, y)):
        return False
    try:
        return math.isclose(float(x), float(y), rel_tol=1e-11, abs_tol=1e-13)
    except ValueError:
        return False


def compare(a, b):
    if not b.is_file():
        return "missing"
    if sha(a) == sha(b):
        return "identical"
    if a.suffix == ".json":
        left, right = (json.loads(p.read_text(encoding="utf8")) for p in (a, b))
        if a.name == "manifest.json":
            for obj in (left, right):
                obj.pop("written_utc", None)
        else:
            for obj in (left, right):
                stamp = obj.pop("_provenance", {})
                if stamp.get("synthetic", False):
                    return "synthetic"
        if left == right:
            return "same JSON values"
    if a.suffix == ".csv":
        with a.open(encoding="utf8", newline="") as x, b.open(encoding="utf8", newline="") as y:
            left, right = list(csv.reader(x)), list(csv.reader(y))
            if left == right:
                return "same cells"
            if (len(left) == len(right) and left[0] == right[0] and
                    all(len(r) == len(s) and all(close_cell(u, v) for u, v in zip(r, s))
                        for r, s in zip(left, right))):
                return "floating-point differences"
    if a.suffix == ".png":
        with Image.open(a) as x, Image.open(b) as y:
            if x.convert("RGBA") == y.convert("RGBA"):
                return "same pixels"
    if a.suffix == ".pdf" and pdf_text(a) == pdf_text(b):
        return "same PDF text"
    return "changed"


def main(base):
    fixture = json.loads((ROOT / "tests/retention_baseline.json").read_text())
    expected = fixture["files"]
    paths = set(expected) - {"provenance.json"}  # historical attestation, never regenerated
    actual = {p.relative_to(base / "output").as_posix()
              for p in (base / "output").rglob("*") if p.is_file()}
    errors = []
    with (base / "comparison.csv").open("w", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(["artifact", "result", "published_sha256", "replay_sha256"])
        for name in sorted(paths | actual):
            a, b = ROOT / "output" / name, base / "output" / name
            result = compare(a, b) if name in paths else "unexpected"
            if name in paths:
                data = a.read_bytes()
                if a.suffix in {".csv", ".json"}:
                    data = data.replace(b"\r\n", b"\n")
                if hashlib.sha256(data).hexdigest() != expected[name]:
                    result = "baseline drift"
            writer.writerow([name, result, sha(a) if a.exists() else "", sha(b) if b.exists() else ""])
            if result in {"missing", "changed", "unexpected", "synthetic", "baseline drift"}:
                errors.append(name)
    print(f"{len(paths)} expected artifacts, {len(errors)} requiring review", *errors, sep="\n")
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
