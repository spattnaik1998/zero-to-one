"""Reproduce H6 in a credential-free child process, then compare retained results."""
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
NOTEBOOK = Path("notebooks/06_H6_stagnation.ipynb")


def execute():
    work = Path.cwd()
    sys.path.insert(0, str(work))
    violations = []

    def block(*args, **kwargs):
        violations.append("legacy provider or network")
        raise RuntimeError("Only the SQL Server snapshot may supply evidence")

    def guard(event, args):
        if event in ("socket.connect", "socket.getaddrinfo"):
            block()
        if event == "open" and isinstance(args[0], str):
            path = Path(args[0]).absolute()
            if path.name == ".env" or any(path.is_relative_to(base / folder)
                    for base in (ROOT, work) for folder in ("data", "reference", "output")
                    if not (base == work and folder == "output")):
                block()

    sys.addaudithook(guard)
    import thiel_common as tc
    tc.load_env = tc._need = tc.fred = tc._fred_raw = tc.bls_series = tc._synthetic_fred = block
    if tc.SYNTHETIC:
        raise RuntimeError("Synthetic mode enabled")
    scope = {"__name__": "__main__", "display": print}
    for i, cell in enumerate(json.loads(NOTEBOOK.read_bytes())["cells"]):
        if cell["cell_type"] == "code":
            exec(compile("".join(cell["source"]), f"H6 cell {i}", "exec"), scope)
    reader = scope["economy"]
    if violations or len(reader.requested) != 19:
        raise RuntimeError(f"Unexpected inputs: {violations}, {reader.requested}")
    info = dict(snapshot=reader.snapshot_id, violations=violations,
                inputs={s:reader.sources[s] for s in sorted(reader.requested)})
    Path("inputs.json").write_text(json.dumps(info,indent=2))


def compare_csv(first, second):
    def read(path):
        with path.open(encoding="utf-8-sig", newline="") as f:
            return list(csv.reader(f))
    a, b = read(first), read(second)
    if len(a) != len(b) or a[0] != b[0]:
        raise ValueError(f"Table shape or column mismatch in {first.name}")
    differences = []
    for i, (left, right) in enumerate(zip(a, b), 1):
        for j, (x, y) in enumerate(zip(left, right, strict=True)):
            if x == y:
                continue
            if not all("." in v or "e" in v.lower() for v in (x,y)) or not math.isclose(
                    float(x), float(y), rel_tol=1e-11, abs_tol=1e-13):
                raise ValueError(f"{first.name} row {i} column {j}: {x} vs {y}")
            differences.append(abs(float(x)-float(y)))
    return dict(rows=len(a)-1, rounding_differences=len(differences),
                max_absolute_difference=max(differences,default=0))


def compare(work):
    import ast
    from PIL import Image
    import pdfplumber

    result = json.loads((work/"inputs.json").read_bytes())
    published, rebuilt = ROOT/"output", work/"output"
    baseline = json.loads((ROOT/"tests/retention_baseline.json").read_bytes())
    report = ast.parse((ROOT/"findings_report.py").read_text(encoding="utf8"))
    verdicts = next(ast.literal_eval(node.value) for node in report.body
                    if isinstance(node, ast.Assign) and any(
                        isinstance(target, ast.Name) and target.id == "VERDICTS" for target in node.targets))
    if verdicts[6] != baseline["verdicts"]["6"]:
        raise ValueError("H6 verdict changed")
    files = {p:h for p,h in baseline["files"].items() if Path(p).name.startswith("h6")}
    if set(files) != {p.relative_to(rebuilt).as_posix() for p in rebuilt.rglob("*") if p.is_file()}:
        raise ValueError("H6 artifact inventory mismatch")
    result.update(tables={}, figures={}, verdict=baseline["verdicts"]["6"])
    for name, digest in files.items():
        a, b = published/name, rebuilt/name
        data = a.read_bytes()
        if a.suffix in (".csv",".json"):
            data = data.replace(b"\r\n", b"\n")
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"Published baseline changed: {name}")
        if a.suffix == ".csv":
            result["tables"][a.name] = compare_csv(a,b)
        elif a.suffix == ".json":
            expected, actual = json.loads(data), json.loads(b.read_bytes())
            if actual.pop("_provenance")["synthetic"] is not False or expected != actual:
                raise ValueError("H6 summary differs from retained publication")
            result["summary"] = "exact excluding provenance"
        elif a.suffix == ".png":
            with Image.open(a) as original, Image.open(b) as new:
                result["figures"][a.name] = "same pixels" if original.convert("RGBA")==new.convert("RGBA") else "pixels differ"
        else:
            with pdfplumber.open(a) as original, pdfplumber.open(b) as new:
                result["figures"][a.name] = "same text" if [p.extract_text() for p in original.pages]==[p.extract_text() for p in new.pages] else "text differs"
    (work/"validation.json").write_text(json.dumps(result,indent=2))
    return result


def run(snapshot):
    (ROOT/"build").mkdir(exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="h6-sql-",dir=ROOT/"build"))
    shutil.copytree(ROOT/"research_analysis", work/"research_analysis", ignore=shutil.ignore_patterns("__pycache__"))
    print(work, flush=True)
    for item in [NOTEBOOK, Path("thiel_common.py"), Path("research_data/__init__.py"),
                 Path("research_data/database.py"), Path("research_data/economic_reader.py")]:
        (work/item).parent.mkdir(exist_ok=True)
        shutil.copyfile(ROOT/item, work/item)
    env = {k:v for k,v in os.environ.items() if k.upper() in {
        "SYSTEMROOT","PATH","COMPUTERNAME","TEMP","TMP","USERPROFILE","LOCALAPPDATA",
        "APPDATA","WINDIR","HOME","COMSPEC","SYSTEMDRIVE"}}
    env.update(MPLBACKEND="Agg", THIEL_SQL_SNAPSHOT=str(snapshot))
    with (work/"notebook.log").open("wb") as log:
        subprocess.run([sys.executable,"-I","-X","utf8",__file__,"--worker"],
                       cwd=work,env=env,stdout=log,check=True)
    report = compare(work)
    print(json.dumps({k:v for k,v in report.items() if k!="inputs"},indent=2))


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"]:
        execute()
    else:
        run(int(sys.argv[1]))
