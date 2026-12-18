"""Build all research artifacts in scratch from one pinned SQL Server snapshot."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import platform
import runpy
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def worker(job):
    work = Path.cwd()
    sys.path.insert(0,str(work))
    platform.uname()
    violations = []

    def block(*args,**kwargs):
        violations.append("non-SQL source or network")
        raise RuntimeError("Forbidden input during SQL rebuild")

    def audit(event,args):
        if event in ("socket.connect","socket.getaddrinfo","subprocess.Popen"):
            block()
        if event=="open" and isinstance(args[0],str):
            path = Path(args[0]).resolve()
            if path.name==".env" or any(path.is_relative_to(base/folder)
                    for base in (ROOT,work) for folder in ("data","reference")):
                block()
            if path.is_relative_to(ROOT/"output") or (
                    path.is_relative_to(ROOT/"build") and not path.is_relative_to(work)):
                block()

    sys.addaudithook(audit)
    import thiel_common as tc
    from research_data import sec_reader, market_reader, labor_reader
    tc.load_env = tc._need = tc.fred = tc.bls_series = tc._fred_raw = block
    snapshot = int(os.environ["THIEL_SQL_SNAPSHOT"])
    if tc.SYNTHETIC:
        block()
    if job.suffix==".py":
        scope = runpy.run_path(str(job),run_name="__main__")
    else:
        scope = dict(__name__="__main__",display=print)
        for i,c in enumerate(json.loads(job.read_bytes())["cells"]):
            if c["cell_type"]=="code":
                exec(compile("".join(c["source"]),f"{job} cell {i}","exec"),scope)
    inputs = {}
    economy = scope.get("economy")
    for module in (sec_reader,market_reader,labor_reader):
        if module._pinned.cache_info().currsize:
            reader = module.current()
            if reader.snapshot_id!=snapshot:
                block()
            if module==sec_reader:
                inputs["SEC"] = sorted(k for k,v in reader.inputs.items() if v[0] in reader.used)
            else:
                inputs[module.__name__] = sorted(reader.used)
            if module==labor_reader:
                economy = reader.economy
    if economy is not None:
        if economy.snapshot_id!=snapshot:
            block()
        inputs["economic"] = {k:economy.sources[k] for k in sorted(economy.requested)}
    if violations or (job.name!="findings_report.py" and not any(inputs.values())):
        raise RuntimeError(f"Invalid source trace for {job}")
    Path(job.stem+".trace.json").write_text(json.dumps(dict(snapshot=snapshot,inputs=inputs,
                                                            violations=violations),indent=2))


def build(snapshot):
    (ROOT/"build").mkdir(exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="sql-rebuild-",dir=ROOT/"build"))
    print(work,flush=True)
    jobs = [p.relative_to(ROOT) for p in sorted((ROOT/"notebooks").glob("0[1-8]_*.ipynb"))]
    if len(jobs)!=8:
        raise ValueError("Expected eight notebooks")
    jobs.append(Path("panels.py"))
    report = Path("findings_report.py")
    for p in [*jobs,report,Path("thiel_common.py"),*(Path("research_data")/f"{m}.py"
            for m in ("__init__","database","labor_reader","economic_reader","market_reader","sec_reader"))]:
        (work/p).parent.mkdir(exist_ok=True)
        shutil.copyfile(ROOT/p,work/p)
    env = {k:v for k,v in os.environ.items() if k.upper() in {
        "SYSTEMROOT","PATH","COMPUTERNAME","TEMP","TMP","USERPROFILE","LOCALAPPDATA",
        "APPDATA","WINDIR","HOME","COMSPEC","SYSTEMDRIVE"}}
    env.update(MPLBACKEND="Agg",THIEL_SQL_SNAPSHOT=str(snapshot),PYTHONHASHSEED="0",
               PYTHONIOENCODING="utf-8",PYTHONUTF8="0")

    def run(job):
        with (work/(job.stem+".log")).open("wb") as log:
            rc = subprocess.run([sys.executable,"-s",__file__,"--worker",str(job)],
                                cwd=work,env=env,stdout=log,stderr=subprocess.STDOUT).returncode
        print(job,rc,flush=True)
        return rc

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(run,jobs))
    if any(results) or run(report):
        raise RuntimeError(f"Inspect logs under {work}")
    return work


if __name__=="__main__":
    if sys.argv[1]=="--worker":
        worker(Path(sys.argv[2]))
    else:
        build(int(sys.argv[1]))
