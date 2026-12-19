"""Rebuild H1, H2, H4, H5 with only sealed views and compare the frozen replay."""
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
IDS = (1,2,4,5)


def worker(n):
    work = Path.cwd()
    sys.path.insert(0, str(work))
    violations = []

    def block(*args, **kwargs):
        violations.append("forbidden input")
        raise RuntimeError("SQL-only validation")

    def guard(event,args):
        if event in ("socket.connect","socket.getaddrinfo"):
            block()
        if event=="open" and isinstance(args[0],str):
            p = Path(args[0]).resolve()
            if p.name==".env" or p.is_relative_to(ROOT/"output") or any(
                    p.is_relative_to(base/folder) for base in (ROOT,work) for folder in ("data","reference")):
                block()

    sys.addaudithook(guard)
    import thiel_common as tc
    from research_data import market_reader, sec_reader
    tc.load_env = tc._need = tc.fred = tc._fred_raw = tc.bls_series = block
    nb = next(Path("notebooks").glob(f"0{n}_*.ipynb"))
    scope = dict(__name__="__main__", display=print)
    for i,cell in enumerate(json.loads(nb.read_bytes())["cells"]):
        if cell["cell_type"]=="code":
            exec(compile("".join(cell["source"]),f"H{n} cell {i}","exec"),scope)
    reader = market_reader.current()
    if violations or tc.SYNTHETIC or not reader.used:
        raise RuntimeError("Unexpected input path")
    sec = sec_reader.current() if n in (1,2,5) else None
    Path(f"h{n}-inputs.json").write_text(json.dumps(dict(
        snapshot=reader.snapshot_id, markets=sorted(reader.used),
        sec=sorted(sec.used) if sec else [], violations=violations),indent=2))


def run(snapshot):
    work = Path(tempfile.mkdtemp(prefix="markets-",dir=ROOT/"build"))
    shutil.copytree(ROOT/"research_analysis", work/"research_analysis", ignore=shutil.ignore_patterns("__pycache__"))
    print(work,flush=True)
    for path in [ROOT/"thiel_common.py", *(ROOT/"notebooks").glob("0[1245]_*.ipynb"),
                 *(ROOT/"research_data"/f"{m}.py" for m in ("__init__","database","market_reader","sec_reader"))]:
        target = work/path.relative_to(ROOT)
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(path,target)
    env = {k:v for k,v in os.environ.items() if k.upper() in {
        "SYSTEMROOT","PATH","COMPUTERNAME","TEMP","TMP","USERPROFILE","LOCALAPPDATA",
        "APPDATA","WINDIR","HOME","COMSPEC","SYSTEMDRIVE"}}
    env.update(MPLBACKEND="Agg",THIEL_SQL_SNAPSHOT=str(snapshot))
    jobs = {}
    for n in IDS:
        with (work/f"h{n}.log").open("wb") as log:
            jobs[n] = subprocess.Popen([sys.executable,"-I","-X","utf8",__file__,"--worker",str(n)],
                                       cwd=work, env=env, stdout=log,stderr=log)
    failed = [n for n,job in jobs.items() if job.wait()]
    if failed:
        raise RuntimeError(f"See worker logs for {failed}")
    compare(work)


def compare(work):
    from compare_replay import compare, sha
    archive = ROOT/"build/step1/windows-replay.zip"
    if sha(archive)!=archive.with_suffix(".sha256").read_text().split()[0]:
        raise ValueError("Frozen replay changed")
    baseline = json.loads((ROOT/"tests/retention_baseline.json").read_bytes())
    files = {k:v for k,v in baseline["files"].items()
             if Path(k).name.startswith(tuple(f"h{n}" for n in IDS))}
    result = {}
    failed = []
    with ZipFile(archive) as z:
        for n in IDS:
            trace = json.loads((work/f"h{n}-inputs.json").read_bytes())
            reads = z.read(next(k for k in z.namelist() if k.startswith(f"0{n}_") and k.endswith(".reads")))
            expected = {Path(k).stem for k in reads.decode().splitlines() if "/sec/" not in k}
            if set(trace["markets"])!=expected:
                failed.append((n,sorted(expected.symmetric_difference(trace["markets"]))))
        for name,digest in files.items():
            frozen = work/"retained"/name
            frozen.parent.mkdir(exist_ok=True,parents=True)
            frozen.write_bytes(z.read("output/"+name))
            rebuilt = work/"output"/name
            pub = ROOT/"output"/name
            data = pub.read_bytes()
            if pub.suffix in (".csv",".json"):
                data = data.replace(b"\r\n",b"\n")
            if hashlib.sha256(data).hexdigest()!=digest:
                raise ValueError(f"Publication changed: {name}")
            a,b = compare(frozen,rebuilt),compare(pub,rebuilt)
            result[name] = dict(replay=a,publication=b)
            if a in ("changed","missing","synthetic") or (pub.suffix in (".csv",".json") and b=="changed"):
                failed.append(name)
    actual = {p.relative_to(work/"output").as_posix() for p in (work/"output").rglob("*") if p.is_file()}
    if actual!=set(files):
        failed.extend(actual.symmetric_difference(files))
    (work/"validation.json").write_text(json.dumps(result,indent=2))
    if failed:
        raise ValueError(failed)
    print(len(result),"artifacts verified")


if __name__=="__main__":
    if sys.argv[1]=="--worker":
        worker(int(sys.argv[2]))
    elif sys.argv[1]=="--compare":
        compare(Path(sys.argv[2]))
    else:
        run(int(sys.argv[1]))
