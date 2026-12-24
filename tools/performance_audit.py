"""Offline O07 benchmarks. Run each workload separately with python -I."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import math
from pathlib import Path
import statistics
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]


def stats(samples):
    if not samples or any(not math.isfinite(x) or x < 0 for x in samples):
        raise ValueError("Missing or invalid timings")
    return dict(n=len(samples), p50_ms=statistics.median(samples),
                p95_ms=sorted(samples)[math.ceil(.95 * len(samples)) - 1],
                max_ms=max(samples), samples_ms=samples)


def timed(fn, *args):
    start = time.perf_counter()
    value = fn(*args)
    return value, (time.perf_counter() - start) * 1000


def sql(out):
    from research_data.database import connect, approved_snapshot
    queries = {
        "health": ("SELECT COUNT(*), SUM(CAST(fact_count AS bigint)) FROM research.data_health "
                   "WHERE snapshot_id=4", (356, 1016828)),
        "economic": ("SELECT COUNT(*) FROM research.economic_indicator WHERE snapshot_id=4", (14533,)),
        "sec": ("SELECT COUNT(*) FROM research.sec_frame WHERE snapshot_id=4", (724897,)),
    }
    result = {}
    with connect() as db:
        assert approved_snapshot(db) == 4
        for key, (statement, expected) in queries.items():
            def run():
                return tuple(db.execute(statement + " OPTION (MAXDOP 1)").fetchone())
            samples = []
            for _ in range(6 if key == "health" else 21):
                actual, ms = timed(run)
                assert actual == expected, (key, actual)
                samples.append(ms)
            result[key] = dict(first_ms=samples[0], warm=stats(samples[1:]), counts=expected)
            print(key, result[key]["warm"]["p50_ms"], flush=True)
        assert approved_snapshot(db) == 4
    return result


def search(out):
    from tools.retrieval_audit import TRIAL, MODEL, _key, duckdb, np, retrieval_smoke, frozen
    tools, _ = frozen()
    cases = retrieval_smoke.CASES
    with duckdb.connect(str(TRIAL / "cache/embeddings.duckdb"), read_only=True) as conn:
        vectors = [np.array(conn.execute("SELECT vector FROM vectors WHERE key=? AND model=?",
                       [_key(MODEL, c.query), MODEL]).fetchone()[0], dtype=np.float32) for c in cases]
    assert len(cases) == 25
    result = {}
    for mode in ("hybrid", "bm25", "dense"):
        samples, baseline = [], []
        for cycle in range(11):
            hits = []
            for case, vec in zip(cases, vectors, strict=True):
                index = tools.indexes[case.index]
                batch, ms = timed(index.search, case.query, vec, 5, None, mode)
                assert any(case.matches(hit) for hit in batch)
                hits.append([hit.doc_id for hit in batch])
                if cycle:
                    samples.append(ms)
            if not cycle:
                baseline = hits
            assert hits == baseline
        result[mode] = stats(samples)
    return result


def main():
    import psutil  # Optional for the benchmark CLI only.
    if not sys.flags.isolated or not __debug__:
        raise RuntimeError("Use python -I with assertions enabled")
    sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
    from tools.fixture_ci import local_only
    sys.addaudithook(local_only)
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    step, folder = sys.argv[1:]
    if step not in ("sql", "search", "chat", "sandbox") or not folder.isalnum():
        raise ValueError("Expected workload and new run label")
    out = ROOT / "build/o07" / folder / step
    out.mkdir(parents=True, exist_ok=False)
    process = psutil.Process()
    before = time.process_time()
    result, elapsed = timed(globals()[step], out)
    memory = process.memory_info()
    record = dict(workload=step, elapsed_ms=elapsed, cpu_s=time.process_time()-before,
                  rss_bytes=memory.rss, peak_bytes=getattr(memory, "peak_wset", None),
                  result=result)
    (out / "report.json").write_text(json.dumps(record, indent=2, allow_nan=False))
    print(step, "passed", round(elapsed), "ms")



def sandbox(out):
    from tools.retrieval_audit import frozen
    from rag.analysis.sandbox import Sandbox, SandboxError
    tools, _ = frozen()
    pool = Sandbox(tools.release.path / "panels", max_running=1, work_dir=out)
    args = ("h2_share_margin", {"sic_codes": ["737"]})
    def refused(message):
        try:
            pool.run(*args)
        except SandboxError as exc:
            assert message in str(exc), str(exc)
            return
        raise AssertionError("Expected refusal")
    pool.timeout_s = .1
    with pool._slots:
        _, busy = timed(refused, "busy")
    _, timeout = timed(refused, "was stopped")
    assert not pool._cache
    pool.timeout_s = 120
    run, cold = timed(pool.run, *args)
    assert round(run.values["coef"], 2) == .85
    samples = []
    for _ in range(50):
        cached, ms = timed(pool.run, *args)
        assert cached is run
        samples.append(ms)
    return dict(busy_ms=busy, timeout_ms=timeout, recovery_ms=cold,
                coefficient=run.values["coef"], cached=stats(samples))


def chat(out):
    import shutil
    from dataclasses import replace
    from chat_support import Http, make_chat, serving, ScriptedClaude, call, reply, said
    from tools.retrieval_audit import frozen
    tools, _ = frozen()
    query = {"sql": "SELECT count(*) AS survivors FROM h3c_top20_2014 WHERE still_top20"}
    source = tools.call("query_table", query)["results"][0]
    assert source["rows"] == [[8]]
    users = [f"analyst{i}" for i in range(10)]
    def prompt(wave, i):
        return f"Study {wave}-{i}. How many firms remained in the top 20?"
    waves = [1] * 10 + [4] * 5 + [10] * 3
    single_waves = len(waves)
    waves += [10]
    script = {prompt(w, i): [reply(call("lookup", "query_table", **query), stop="tool_use"),
                             reply(said("8 firms remained.", source["source_id"]))]
              for w, size in enumerate(waves) for i in range(size)}
    for i in range(10):
        question = prompt(single_waves, i) + " Include H3's verdict."
        del script[prompt(single_waves, i)]
        script[question] = [
            reply(call("claim", "get_claim", id="H3"), stop="tool_use"),
            reply(call("lookup", "query_table", **query), stop="tool_use"),
            reply(said("H3: Holds, with a twist. ", "claim:H3"),
                  said("8 firms remained.", source["source_id"]))]
    client = ScriptedClaude(script)
    app = make_chat(tools, client, out / "audit", evaluated=False, workers=4)
    (out / "releases").mkdir()
    shutil.copytree(tools.release.path, out / "releases" / tools.release.release_id)
    shutil.copytree(tools.release.path.parents[1] / "trusted", out / "trusted")
    (out / "releases/CURRENT").write_text(tools.release.release_id)
    app.settings = replace(app.settings, build_dir=out)
    samples = {n: [] for n in set(waves)}
    samples["multi10"] = []
    owners = {}
    with serving(app, users=users) as (port, auth):
        clients = [Http(port) for _ in users]
        for user, http in zip(users, clients):
            http.sign_in(auth.codes[user])
        with ThreadPoolExecutor(max_workers=10) as executor:
            for w, size in enumerate(waves):
                created = [http.post("/api/conversations") for http in clients[:size]]
                assert all(response[0] in (200, 201) for response in created), created[0][0]
                ids = [response[2]["id"] for response in created]
                assert clients[-1].get("/api/conversations/" + ids[0])[0] == 404
                barrier = threading.Barrier(size)
                def ask(i):
                    barrier.wait(timeout=10)
                    http = clients[i]
                    path = "/api/conversations/" + ids[i] + "/questions"
                    start = time.perf_counter()
                    question = prompt(w, i)
                    if w == single_waves:
                        question += " Include H3's verdict."
                    assert http.post(path, {"question": question})[0] == 202
                    turn = http.wait(ids[i], timeout=40)
                    ms = (time.perf_counter()-start)*1000
                    assert turn["state"] == "done", turn["state"]
                    answer = turn["answer"]
                    assert not answer["flagged"] and not answer["notice"]
                    assert source["source_id"] in {s["id"] for s in answer["sources"]}
                    if w == single_waves:
                        assert "claim:H3" in {s["id"] for s in answer["sources"]}
                    return ms, answer["record_id"]
                for i, (ms, rid) in enumerate(executor.map(ask, range(size))):
                    owners[rid] = users[i]
                    samples["multi10" if w == single_waves else size].append(ms)
    assert len(client.requests) == 2 * sum(waves) + 10
    assert not app.audit.verify()
    assert len(owners) == sum(waves)
    assert {r["record_id"]: r["user"] for _, _, r in app.audit.records()
            if r["event"] == "answer"} == owners
    return {str(n): stats(values) for n, values in samples.items()}


if __name__ == "__main__":
    main()
