"""Rebuild the retained SEC panels in isolation and compare all four file digests."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def worker():
    base = Path.cwd()
    sys.path.insert(0, str(base))
    violations = []

    def guard(event, args):
        if event in ("socket.connect","socket.getaddrinfo"):
            violations.append(event)
            raise RuntimeError("Network unavailable")
        if event == "open" and isinstance(args[0], str):
            path = Path(args[0]).absolute()
            if path.name == ".env" or path.is_relative_to(ROOT/"output") or any(
                    path.is_relative_to(folder/"data") for folder in (ROOT,base)):
                violations.append(path.name)
                raise RuntimeError("Cache and published evidence unavailable")

    sys.addaudithook(guard)
    import panels
    from research_data.sec_reader import current

    reader = current()
    dependencies = {}
    results = panels.build(dependencies)
    panels.write(results)
    if violations or panels.tc.SYNTHETIC or len(reader.inputs) != 278:
        raise RuntimeError("Unexpected SEC build inputs")
    Path("dependencies.json").write_text(json.dumps({
        "snapshot": reader.snapshot_id, "panels": dependencies,
        "inputs": len(reader.inputs), "violations": violations}, indent=2))


def check(folder):
    folder = Path(folder)
    baseline = json.loads((ROOT/"tests/retention_baseline.json").read_bytes())["files"]
    manifest = json.loads((folder/"manifest.json").read_bytes())
    if manifest["synthetic"] or len(manifest["files"]) != 4:
        raise ValueError("Incomplete panel build")
    for name, details in manifest["files"].items():
        digest = hashlib.sha256((folder/name).read_bytes()).hexdigest()
        ok = digest == details["sha256"] == baseline["panels/"+name]
        print(name, details["rows"], digest, ok)
        if not ok:
            raise ValueError(f"Panel differs: {name}")


def run(snapshot):
    (ROOT/"build").mkdir(exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="sec-sql-",dir=ROOT/"build"))
    shutil.copytree(ROOT/"research_analysis", work/"research_analysis", ignore=shutil.ignore_patterns("__pycache__"))
    print(work,flush=True)
    for name in ("thiel_common.py","panels.py","research_data/__init__.py",
                 "research_data/database.py","research_data/sec_reader.py"):
        (work/name).parent.mkdir(exist_ok=True)
        shutil.copyfile(ROOT/name,work/name)
    env = {k:v for k,v in os.environ.items() if k.upper() in {
        "SYSTEMROOT","PATH","COMPUTERNAME","TEMP","TMP","USERPROFILE","LOCALAPPDATA",
        "APPDATA","WINDIR","HOME","COMSPEC","SYSTEMDRIVE"}}
    env["THIEL_SQL_SNAPSHOT"] = str(snapshot)
    subprocess.run([sys.executable,"-I",__file__,"--worker"],cwd=work,env=env,check=True)
    check(work/"output/panels")


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"]:
        worker()
    else:
        run(int(sys.argv[1]))
