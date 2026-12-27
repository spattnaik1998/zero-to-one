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


def frame_evidence(scope):
    """Ordered index, schema, missingness and values for notebook intermediates."""
    import hashlib
    import pandas as pd
    result = {}
    for name, value in scope.items():
        if not isinstance(value, (pd.Series, pd.DataFrame)):
            continue
        frame = value.to_frame() if isinstance(value, pd.Series) else value
        digest = hashlib.sha256()
        for part in [frame.index, *[col for _, col in frame.items()]]:
            try:
                hashed = pd.util.hash_pandas_object(part, index=False)
            except TypeError:
                hashed = pd.util.hash_pandas_object(part.astype(str), index=False)
            digest.update(hashed.values.tobytes())
        result[name] = dict(rows=len(frame), columns=list(map(str, frame.columns)),
                            types=list(map(str, frame.dtypes)), nulls=frame.isna().sum().tolist(),
                            index=list(map(str, frame.index.names)), digest=digest.hexdigest())
    return result


def guard():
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
    tc.load_env = tc._need = tc.fred = tc.bls_series = tc._fred_raw = block
    snapshot = int(os.environ["THIEL_SQL_SNAPSHOT"])
    if tc.SYNTHETIC:
        block()
    return snapshot, violations, block


def worker(job):
    checks = guard()
    if job.suffix==".py":
        scope = runpy.run_path(str(job),run_name="__main__")
    else:
        scope = dict(__name__="__main__",display=print)
        frames = {}
        for i,c in enumerate(json.loads(job.read_bytes())["cells"]):
            if c["cell_type"]=="code":
                exec(compile("".join(c["source"]),f"{job} cell {i}","exec"),scope)
                frames[str(i)] = frame_evidence(scope)
        Path(job.stem+".frames.json").write_text(json.dumps(frames))
    record_inputs(job, scope, *checks)


def record_inputs(job, scope, snapshot, violations, block):
    from research_data import sec_reader, market_reader, labor_reader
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


def kernel_worker(job):
    """Run one real kernel with the same guard and evidence as the script worker."""
    import nbformat
    from nbclient import NotebookClient
    from jupyter_client import KernelManager

    nb = nbformat.read(job, as_version=4)
    code = nbformat.v4.new_code_cell
    cells = [code(f"import sys; sys.path.insert(0, {str(ROOT / 'tools')!r})\n"
                  "import sql_rebuild as _audit\n"
                  "_checks = _audit.guard()\n_frames = {}")]
    for i, cell in enumerate(nb.cells):
        cells.append(cell)
        if cell.cell_type == "code":
            cells.append(code(f"_frames['{i}'] = _audit.frame_evidence(globals())"))
    cells.append(code(f"_job = _audit.Path({str(job)!r})\n"
                      "_audit.record_inputs(_job, globals(), *_checks)\n"
                      "_audit.Path(_job.stem+'.frames.json').write_text(_audit.json.dumps(_frames))"))
    nb.cells = cells
    manager = KernelManager(kernel_name="python3")
    manager.kernel_spec.argv[0] = sys.executable
    client = NotebookClient(nb, km=manager, timeout=1800, startup_timeout=180)
    try:
        client.execute()
    finally:
        if manager.has_kernel:
            manager.shutdown_kernel(now=True)


def build(snapshot, kernels=False):
    if Path(sys.prefix).resolve().is_relative_to(ROOT / "build"):
        raise ValueError("SQL rebuild blocks reads from other build directories. "
                         "Install the builder in .builder or outside this checkout.")
    (ROOT/"build").mkdir(exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="sql-rebuild-",dir=ROOT/"build"))
    shutil.copytree(ROOT/"research_analysis", work/"research_analysis", ignore=shutil.ignore_patterns("__pycache__"))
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
            mode = "--kernel" if kernels and job.suffix == ".ipynb" else "--worker"
            rc = subprocess.run([sys.executable,"-s",__file__,mode,str(job)],
                                cwd=work,env=env,stdout=log,stderr=subprocess.STDOUT).returncode
        print(job,rc,flush=True)
        return rc

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(run,jobs))
    if any(results) or run(report):
        raise RuntimeError(f"Inspect logs under {work}")
    return work


if __name__=="__main__":
    if sys.argv[1] == "--kernel":
        kernel_worker(Path(sys.argv[2]))
    elif sys.argv[1]=="--worker":
        worker(Path(sys.argv[2]))
    else:
        build(int(sys.argv[1]), "--kernels" in sys.argv)
