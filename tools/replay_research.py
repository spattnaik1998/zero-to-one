"""Replay research in a fresh scratch directory and trace actual cache reads.

Run python tools/replay_research.py from a checkout with the private cache.
Only run trusted notebooks. This is an offline regression harness, not a sandbox.
"""
import csv
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def worker(job):
    base = Path.cwd()
    sys.path.insert(0, str(base))
    reads = set()

    def audit(event, args):
        if event in ("socket.connect", "socket.getaddrinfo"):
            raise RuntimeError("Network disabled during replay")
        if event == "open" and isinstance(args[0], str):
            path = Path(args[0]).absolute()
            if path.is_relative_to(base / "data") or path.is_relative_to(base / "reference"):
                reads.add(path.relative_to(base).as_posix())

    sys.addaudithook(audit)
    import thiel_common as tc
    tc.load_env = lambda: {}

    def missing(key):
        raise RuntimeError(f"Missing cached input requiring {key}")

    tc._need = missing
    import requests

    def offline(*args, **kwargs):
        raise RuntimeError("Uncached provider request")

    requests.sessions.Session.request = offline
    try:
        if job.endswith(".py"):
            runpy.run_path(job, run_name="__main__")
        else:
            notebook = json.loads(Path(job).read_text(encoding="utf8"))
            scope = {"__name__": "__main__", "display": print}
            for i, cell in enumerate(notebook["cells"]):
                if cell["cell_type"] == "code":
                    code = "".join(cell["source"])
                    exec(compile(code, f"{job} cell {i}", "exec"), scope)
    finally:
        Path(Path(job).stem + ".reads").write_text("\n".join(sorted(reads)))


def replay():
    (ROOT / "build").mkdir(exist_ok=True)
    base = Path(tempfile.mkdtemp(prefix="replay-", dir=ROOT / "build"))
    print(base, flush=True)
    for file in ("thiel_common.py", "panels.py", "findings_report.py"):
        shutil.copy2(ROOT / file, base)
    for folder in ("reference", "data/raw", "notebooks", "research_analysis"):
        shutil.copytree(ROOT / folder, base / folder)
    # Replay the frozen helpers and notebooks so SQL cutovers cannot alter legacy reads.
    archive_path = ROOT / "build/step1/final-retained.zip"
    expected = archive_path.with_suffix(".sha256").read_text().split()[0]
    if hashlib.sha256(archive_path.read_bytes()).hexdigest() != expected:
        raise ValueError("Legacy archive changed")
    with ZipFile(archive_path) as archive:
        for path in [base/"thiel_common.py", *sorted((base/"notebooks").glob("*.ipynb"))]:
            path.write_bytes(archive.read(path.relative_to(base).as_posix()))
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "PATH", "SYSTEMROOT", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA",
        "APPDATA", "WINDIR", "HOME", "COMSPEC", "SYSTEMDRIVE"}}
    # SEC frames use Path.read_text() without an encoding in the historical
    # notebook code. Preserve Windows' original locale for exact replication.
    env.update(MPLBACKEND="Agg", PYTHONUTF8="0", PYTHONIOENCODING="utf-8",
               PYTHONHASHSEED="0", THIEL_SYNTHETIC="0", THIEL_SEC_LEGACY="1")
    jobs = [p.relative_to(base).as_posix() for p in sorted((base / "notebooks").glob("*.ipynb"))]
    jobs.extend(["panels.py", "findings_report.py"])
    failed = []
    consumers = {}
    for job in jobs:
        name = Path(job).stem
        with (base / (name + ".log")).open("wb") as log:
            result = subprocess.run([sys.executable, __file__, job], cwd=base,
                                    env=env, stdout=log, stderr=subprocess.STDOUT)
        print(name, result.returncode, flush=True)
        if result.returncode:
            failed.append(name)
        trace = base / (name + ".reads")
        if trace.exists():
            for path in trace.read_text().splitlines():
                consumers.setdefault(path, []).append(name)
    with (base / "consumers.csv").open("w", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(["relative_path", "read_by"])
        for folder in ("data/raw", "reference"):
            for p in sorted((ROOT / folder).rglob("*")):
                if p.is_file():
                    path = p.relative_to(ROOT).as_posix()
                    writer.writerow([path, "|".join(consumers.get(path, []))])
    if failed:
        raise SystemExit(f"Failed jobs: {failed}")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        replay()
    else:
        worker(sys.argv[1])
