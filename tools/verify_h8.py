"""SQL-only H8 regression against the hash-checked Windows retention replay."""
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
NB = Path("notebooks/08_H8_computers_complement.ipynb")


def worker():
    work = Path.cwd()
    sys.path.insert(0,str(work))
    violations = []

    def block(*args,**kwargs):
        violations.append("legacy access")
        raise RuntimeError("H8 requires SQL-only inputs")

    def guard(event,args):
        if event in ("socket.connect","socket.getaddrinfo","subprocess.Popen"):
            block()
        if event=="open" and isinstance(args[0],str):
            path = Path(args[0]).resolve()
            if path.name==".env" or path.is_relative_to(ROOT/"output") or any(
                    path.is_relative_to(base/folder) for base in (ROOT,work) for folder in ("data","reference")):
                block()

    # Windows uses a subprocess for the system version during pandas import.
    import platform
    platform.uname()
    sys.addaudithook(guard)
    import thiel_common as tc
    from research_data.labor_reader import current
    tc.load_env = tc._need = tc.fred = tc.bls_series = tc._fred_raw = block
    scope = dict(__name__="__main__",display=print)
    for i,cell in enumerate(json.loads(NB.read_bytes())["cells"]):
        if cell["cell_type"]=="code":
            exec(compile("".join(cell["source"]),f"H8 cell {i}","exec"),scope)
    reader = current()
    totals = {}
    for key,year in [("o14",2014),("o22",2022),("oE",scope["END"])]:
        d = scope[key]
        total = int(d.emp.sum())
        if total!=scope["P"][f"emp_{year}"].sum():
            raise ValueError(f"Employment changed during grouping for {year}")
        totals[year] = total
    if violations or tc.SYNTHETIC or reader.used!=set(reader.inputs):
        raise ValueError("Unexpected input access")
    report = dict(snapshot=reader.snapshot_id,inputs=sorted(reader.used),
                  series=sorted(reader.economy.requested),coverage=scope["cov"],
                  employment=totals,violations=violations)
    Path("inputs.json").write_text(json.dumps(report,indent=2,default=float))


def compare(work):
    from compare_replay import compare, sha
    report = json.loads((work/"inputs.json").read_bytes())
    archive = ROOT/"build/step1/windows-replay.zip"
    if sha(archive)!=archive.with_suffix(".sha256").read_text().split()[0]:
        raise ValueError("Frozen replay changed")
    with (ROOT/"docs/retention-comparison.csv").open(encoding="utf-8-sig") as f:
        frozen = {r["artifact"]:r for r in csv.DictReader(f) if Path(r["artifact"]).name.startswith("h8")}
    actual = {p.relative_to(work/"output").as_posix() for p in (work/"output").rglob("*") if p.is_file()}
    if actual!=set(frozen) or not actual:
        raise ValueError("H8 inventory mismatch")
    failed = []
    report["artifacts"] = {}
    with ZipFile(archive) as z:
        expected = {Path(p).stem for p in z.read(NB.stem+".reads").decode().splitlines()}
        if expected!=set(report["inputs"]+report["series"]):
            raise ValueError("H8 source mismatch")
        for name,row in frozen.items():
            old = work/"retained"/name
            old.parent.mkdir(exist_ok=True,parents=True)
            old.write_bytes(z.read("output/"+name))
            new = work/"output"/name
            pub = ROOT/"output"/name
            if sha(old)!=row["replay_sha256"] or sha(pub)!=row["published_sha256"]:
                raise ValueError(f"Baseline changed for {name}")
            a,b = compare(old,new),compare(pub,new)
            report["artifacts"][name] = dict(replay=a,publication=b)
            if a in {"changed","missing","synthetic"} or b!=row["result"]:
                failed.append(name)
    (work/"validation.json").write_text(json.dumps(report,indent=2))
    if failed:
        raise ValueError(failed)
    print(len(actual),"verified artifacts")


def run(snapshot):
    work = Path(tempfile.mkdtemp(prefix="h8-sql-",dir=ROOT/"build"))
    shutil.copytree(ROOT/"research_analysis", work/"research_analysis", ignore=shutil.ignore_patterns("__pycache__"))
    print(work,flush=True)
    for item in [NB,Path("thiel_common.py"),*(Path("research_data")/f"{m}.py"
                 for m in ("__init__","labor_reader","economic_reader","database"))]:
        (work/item).parent.mkdir(exist_ok=True)
        shutil.copyfile(ROOT/item,work/item)
    env = {k:v for k,v in os.environ.items() if k.upper() in {
        "SYSTEMROOT","PATH","COMPUTERNAME","TEMP","TMP","USERPROFILE","LOCALAPPDATA",
        "APPDATA","WINDIR","HOME","COMSPEC","SYSTEMDRIVE"}}
    env.update(MPLBACKEND="Agg",THIEL_SQL_SNAPSHOT=str(snapshot),PYTHONHASHSEED="0")
    with (work/"worker.log").open("wb") as log:
        subprocess.run([sys.executable,"-s","-X","utf8",__file__,"--worker"],
                       cwd=work,env=env,stdout=log,check=True)
    compare(work)


if __name__=="__main__":
    if sys.argv[1]=="--worker":
        worker()
    else:
        run(int(sys.argv[1]))
