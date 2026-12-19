"""Verify a scratch SQL rebuild against both Step 1 reference sets."""
import ast
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import sys
from zipfile import ZipFile

from compare_replay import compare, sha

ROOT = Path(__file__).resolve().parents[1]


def rendered_pages(previous, fresh):
    """Compare every page at 144 dpi in the same renderer."""
    import pypdfium2 as pdfium
    with pdfium.PdfDocument(previous) as a, pdfium.PdfDocument(fresh) as b:
        if not len(a) or len(a)!=len(b):
            raise ValueError(f"Page count mismatch: {fresh.name}")
        for i in range(len(a)):
            def pixels(doc):
                page = doc[i]
                try:
                    bitmap = page.render(scale=2)
                    return bitmap.width,bitmap.height,hashlib.sha256(bitmap.buffer).digest()
                finally:
                    page.close()
            if pixels(a)!=pixels(b):
                raise ValueError(f"Different rendering: {fresh.name} page {i+1}")
        return len(a)


def check_inputs(work, archive, snapshot):
    jobs = {Path(k).stem for k in archive.namelist() if k.endswith(".reads")}
    if len(jobs)!=10 or {p.name.removesuffix(".trace.json") for p in work.glob("*.trace.json")}!=jobs:
        raise ValueError("Incomplete job traces")
    counts = {}
    for job in sorted(jobs):
        trace = json.loads((work/(job+".trace.json")).read_bytes())
        if trace["snapshot"]!=snapshot or trace["violations"]:
            raise ValueError(f"Invalid snapshot or provider access in {job}")
        inputs = trace["inputs"]
        names = {key for group in inputs.values() for key in group}
        old = archive.read(job+".reads").decode().splitlines()
        # The SQL snapshot already resolves empty unadjusted and adjusted FRED
        # responses to their selected BLS observations.
        fallbacks = {Path(k).stem for k in old if k.startswith("data/raw/bls/")}
        economic = inputs.get("economic",{})
        if fallbacks!={k for k,v in economic.items() if v["provider"]=="BLS"}:
            raise ValueError(f"Fallback mismatch for {job}")
        expected = {Path(k).stem for k in old} - {k.replace("CUUR","CUSR") for k in fallbacks}
        if names!=expected:
            raise ValueError((job,sorted(names^expected)))
        counts[job] = len(names)
    return counts


def verify(work,snapshot):
    baseline = json.loads((ROOT/"tests/retention_baseline.json").read_bytes())
    report = ast.parse((work/"findings_report.py").read_text(encoding="utf8"))
    verdicts = next(ast.literal_eval(node.value) for node in report.body if isinstance(node,ast.Assign)
                    and any(isinstance(t,ast.Name) and t.id=="VERDICTS" for t in node.targets))
    if any(verdicts[int(n)]!=v for n,v in baseline["verdicts"].items()):
        raise ValueError("Verdict drift")
    for name,digest in baseline["files"].items():
        p = ROOT/"output"/name
        data = p.read_bytes()
        if p.suffix in (".json",".csv"):
            data = data.replace(b"\r\n",b"\n")
        if hashlib.sha256(data).hexdigest()!=digest:
            raise ValueError(f"Published baseline changed: {name}")
    with (ROOT/"docs/retention-comparison.csv").open(encoding="utf-8-sig") as f:
        old = {r["artifact"]:r for r in csv.DictReader(f)}
    files = {p.relative_to(work/"output").as_posix() for p in (work/"output").rglob("*") if p.is_file()}
    if files!=set(old) or files!=set(baseline["files"])-{"provenance.json"}:
        raise ValueError(f"Inventory mismatch: {files^set(old)}")
    path = ROOT/"build/step1/windows-replay.zip"
    if sha(path)!=path.with_suffix(".sha256").read_text().split()[0]:
        raise ValueError("Replay archive changed")
    errors = []
    results = {}
    with ZipFile(path) as archive:
        counts = check_inputs(work,archive,snapshot)
        for name,row in old.items():
            previous = work/"retained"/name
            previous.parent.mkdir(parents=True,exist_ok=True)
            previous.write_bytes(archive.read("output/"+name))
            if sha(previous)!=row["replay_sha256"]:
                raise ValueError(f"Retained digest mismatch: {name}")
            fresh = work/"output"/name
            replay = compare(previous,fresh)
            published = compare(ROOT/"output"/name,fresh)
            results[name] = dict(sha256=sha(fresh),replay=replay,publication=published,
                                 original_comparison=row["result"])
            if fresh.suffix==".pdf":
                results[name]["pages"] = rendered_pages(previous,fresh)
            # Git autocrlf can switch a publication between byte and exact cell
            # equality. The normalized publication hash was already pinned above.
            newline_only = (fresh.suffix == ".csv"
                            and {published, row["result"]} == {"identical", "same cells"}
                            and (ROOT/"output"/name).read_bytes().replace(b"\r\n", b"\n")
                            == fresh.read_bytes().replace(b"\r\n", b"\n"))
            if replay not in {"identical","same PDF text","same JSON values","same pixels","same cells"} or (published!=row["result"] and not newline_only):
                errors.append(name)
    manifest = json.loads((work/"output/panels/manifest.json").read_bytes())
    if manifest["synthetic"] or len(manifest["files"])!=4 or any(
            v["sha256"]!=results["panels/"+k]["sha256"] for k,v in manifest["files"].items()):
        raise ValueError("Panel manifest mismatch")
    summary = dict(snapshot=snapshot,sources=counts,verdicts=baseline["verdicts"],
                   replay=Counter(v["replay"] for v in results.values()),
                   publication=Counter(v["publication"] for v in results.values()),errors=errors)
    (work/"validation.json").write_text(json.dumps(dict(**summary,artifacts=results),indent=2))
    print(json.dumps(summary,indent=2))
    if errors:
        raise ValueError("Review differences before acceptance")


if __name__=="__main__":
    verify(Path(sys.argv[1]),int(sys.argv[2]))
