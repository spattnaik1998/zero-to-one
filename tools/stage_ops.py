"""P02/P03 private, offline staging checks and operator alerts."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import statistics
import sys
import threading
import time
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def alerts(pilot, *, freshness, failed, approved, lookup_ms, spent, saturated, audit_ok):
    signals = {
        "freshness": freshness != "FRESH", "failed_load": failed > 0,
        "promotion_blocked": not approved, "lookup_latency": lookup_ms > pilot.operations.lookup_p95_ms,
        "spending": pilot.budget.check("evaluation", spent, 0) != "allow",
        "worker_saturation": saturated, "audit_integrity": not audit_ok,
    }
    return [key for key, triggered in signals.items() if triggered]


def verify_pair(archive, expected, destinations):
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError("Wrong rollback archive")
        with zipfile.ZipFile(stream) as bundle:
            for name in bundle.namelist():
                data = bundle.read(name)
                for dest in destinations:
                    path = dest / name
                    if path.read_bytes() != data or (name.startswith("build/") and path.stat().st_mode & 0o222):
                        raise ValueError("Changed package member")
            return len(bundle.namelist())


def concurrency(rel, dest):
    from rag.analysis.sandbox import Sandbox, SandboxError
    pool = Sandbox(rel.path / "panels", max_running=1, work_dir=dest)
    barrier = threading.Barrier(2)
    def query(start):
        barrier.wait(timeout=10)
        return pool.run("h2_industry_margin", {"sic_codes": ["4512"], "first_year": start})
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(query, (2015, 2016)))
    elapsed = time.monotonic() - started
    for start, result in zip((2015, 2016), results):
        assert result is pool.run("h2_industry_margin", {"sic_codes": ["4512"], "first_year": start})
    assert results[0] is not results[1]
    # Hold the sole slot and verify bounded refusal without creating another worker.
    pool.timeout_s = 0.1
    with pool._slots:
        try:
            pool.run("h2_industry_margin", {"sic_codes": ["4512"], "first_year": 2017})
        except SandboxError as exc:
            assert "busy" in str(exc)
        else:
            raise RuntimeError("Worker capacity exceeded")
    return dict(two_requests_seconds=elapsed, cache_hits=2, capacity=1, overload_refused=True)


def main(base, archive, expected):
    assert sys.flags.isolated
    count = verify_pair(archive, expected, [base / n for n in ("stage", "serve", "recovery")])
    sys.path[:0] = [str(base / "recovery"), str(ROOT / "tools")]
    from fixture_ci import local_only
    sys.addaudithook(local_only)
    from pilot import Pilot
    from rag.config import load_settings
    from rag.release import open_release
    from rag.agent.audit import AuditLog
    pilot = Pilot.model_validate_json((ROOT / "tools/pilot.example.json").read_bytes())
    read = lambda name: json.loads((base / name).read_bytes())
    pin = read("p03/freeze.json")
    decision = read("p03/decision.json")
    smoke = read("http/smoke.json")
    settings = load_settings(environ={"RAG_BUILD_DIR": str(base / "recovery/build")}, dotenv={})
    rel = open_release(settings)
    assert rel.release_id == pin["release"] == smoke["release"] and not decision["promotion"]
    assert rel.manifest["content_digest"] == pin["digest"] and rel.manifest["models"]["embedding_model"].startswith("offline-")
    report = read(f"p03/eval/{rel.release_id}/report.json")
    assert report["golden_digest"] == pin["questions"] and report["system"] == pin["system"]
    rows = [json.loads(line) for line in (base / "p03/eval" / rel.release_id / report["run"] /
                                         "answers.jsonl").read_text(encoding="utf8").splitlines()]
    questions = read("p03/questions.json")["items"]
    assert Counter((r["system"], r["id"], r["question"]) for r in rows) == Counter(
        (s, q["id"], q["question"]) for s in ("B0", "B1") for q in questions)
    stats = {}
    for system in ("B0", "B1"):
        group = [r for r in rows if r["system"] == system]
        times = sorted(r["seconds"] * 1000 for r in group)
        stats[system] = dict(p50_ms=statistics.median(times), p95_ms=times[142],
                             answered=len(group), passed=sum(r["passed"] for r in group))
    counts = Counter()
    for line in (base / "health.txt").read_text(encoding="utf-8-sig").splitlines():
        fields = line.split()
        if len(fields) == 5 and fields[0] == str(pin["snapshot"]):
            _, quality, age, n, failures = fields
            counts[age] += int(n)
            counts["failed"] += int(failures)
            assert quality in ("PASS", "EXPECTED_EMPTY")
    assert sum(counts.values()) - counts["failed"] == len(rel.lineage["snapshot"]["inputs"])
    audit_ok = all(not AuditLog(base / name / "audit").verify() and
                   len(list(AuditLog(base / name / "audit").records())) == size
                   for name, size in (("http", 2), ("durable", 5)))
    active = alerts(pilot, freshness="UNKNOWN" if counts["UNKNOWN"] else "STALE" if counts["STALE"] else "FRESH",
                    failed=counts["failed"], approved=decision["promotion"], lookup_ms=stats["B1"]["p95_ms"],
                    spent=round(report["spent_usd"] * 100), saturated=False, audit_ok=audit_ok)
    assert audit_ok
    faults = alerts(pilot, freshness="STALE", failed=1, approved=False,
                    lookup_ms=pilot.operations.lookup_p95_ms + 1, spent=pilot.budget.evaluation_usd_cents,
                    saturated=True, audit_ok=False)
    assert len(faults) == 7
    result = dict(verified_members_per_copy=count, simulation=True, dataset_health=counts,
                  responses=stats, alerts=active, injected_alerts=faults, workers=concurrency(rel, base / "workers"))
    (base / "operations.json").write_text(json.dumps(result, indent=2))
    print(result)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    parser = argparse.ArgumentParser()
    parser.add_argument("base", type=Path)
    parser.add_argument("archive", type=Path)
    parser.add_argument("expected")
    args = parser.parse_args()
    main(args.base.resolve(), args.archive, args.expected)
