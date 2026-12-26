"""Read-only local operations dashboard. No chat session or provider client."""
import argparse
import asyncio
from collections import Counter
import csv
from datetime import datetime, timezone, timedelta
import json
import math
from pathlib import Path
import re
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import tornado.httpserver
import tornado.netutil
import tornado.web
from rag.agent.audit import AuditLog
from rag.serve.app import Base, SignIn, SignOut, ADDRESS, MAX_BODY
from rag.serve.auth import Auth
from rag.serve.chat import ChatError

HERE = Path(__file__).resolve().parent
BUILD = HERE.parent / "build"
TRIAL = "r20261220-f8b06501ca"


def check(ok):
    if not ok:
        raise ValueError("Evidence inconsistent")


def number(x):
    check(type(x) in (float, int) and math.isfinite(x) and x >= 0)
    return x


def load(path):
    return json.loads(path.read_bytes())


def sql_health():
    from research_data.database import connect, approved_snapshot
    with connect() as db:
        active = approved_snapshot(db)
        rows = db.execute("""SELECT snapshot_id, quality_status, freshness, last_attempt_state,
            COUNT(*) FROM research.data_health GROUP BY snapshot_id, quality_status,
            freshness, last_attempt_state OPTION (MAXDOP 1)""").fetchall()
        check(rows and all(r[0] == active for r in rows))
        recent = db.execute("""SELECT TOP 5 run_id, state, started_utc, result_snapshot_id
            FROM ingest.run_status ORDER BY run_id DESC""").fetchall()
        check(approved_snapshot(db) == active)
        history = []
        for rid, state, started, snapshot in recent:
            label = state if state in {"failed", "validated", "loading",
                                       "unchanged", "rejected", "started"} else "review"
            history.append([f"Load {int(rid)} · {started:%d %b %H:%M} UTC",
                            label + (f" · #{int(snapshot)}" if snapshot else "")])
        return active, rows, history


def health(build, live, now):
    if live:
        active, groups, history = sql_health()
        label = "Local SQL read"
        alerts = []
        if any(row[1].startswith(("failed", "review", "rejected")) for row in history):
            alerts.append("Review recent load history.")
    else:
        with (build / "o01/summary.csv").open(encoding="utf-8-sig") as f:
            summary, = csv.DictReader(f)
        with (build / "o01/detail.csv").open(encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        active = int(summary["active_id"])
        check(len(rows) == int(summary["selected"]) == len({r["requested_id"] for r in rows})
              and rows and all(int(r["snapshot_id"]) == active for r in rows))
        groups = [(active, r["quality_status"], r["freshness"], r["last_attempt_state"], 1)
                  for r in rows]
        stamp = datetime.fromisoformat(summary["checked_utc"]).replace(tzinfo=timezone.utc)
        check(stamp <= now)
        label = f"O01 · {stamp:%Y-%m-%d %H:%M} UTC"
        alerts = ["Stored SQL check is over 24 hours old."] if now-stamp > timedelta(days=1) else []
        history = [["Load history", "Use --sql"]]
    total = sum(r[-1] for r in groups)
    passed = sum(n for _, q, _, _, n in groups if q == "PASS")
    empty = sum(n for _, q, _, _, n in groups if q == "EXPECTED_EMPTY")
    unknown = sum(n for _, _, f, _, n in groups if f != "FRESH")
    failed = sum(n for _, _, _, s, n in groups if s == "failed")
    if unknown:
        alerts.append(f"{unknown} selections lack confirmed freshness.")
    if failed or total != passed + empty:
        alerts.append("Review failed loads or data quality exceptions.")
    return label, [["Active snapshot", f"#{active}"], ["Selected datasets", total],
                   ["Quality passed", passed], ["Expected empty", empty],
                   ["Freshness unconfirmed", unknown], ["Latest loads failed", failed]] + history, alerts


def release(b):
    rid = (b / "releases/CURRENT").read_text().strip()
    check(re.fullmatch(r"r\d{8}-[a-f0-9]{10}", rid))
    manifest = load(b / "releases" / rid / "manifest.json")
    check(manifest["release_id"] == rid)
    handover = load(b / "o04-final/checks.json")
    check(handover["active"] == rid and handover["deployment"] == "HOLD")
    return "Local pointer · O04 review", [["Active", rid], ["Trial", TRIAL],
           ["Pending at handover", number(handover["pending"])]], ["Promotion on hold pending full P03."]


def audit(b):
    log = AuditLog(b / "audit")
    check((log.dir / "HEAD.json").is_file() and not log.verify())
    rows = [r for _, _, r in log.records()]
    check(rows and len(rows) == load(log.dir / "HEAD.json")["seq"])
    answers = [r for r in rows if r["event"] == "answer"]
    failed = sum(r["ok"] is not True for r in answers)
    flagged = sum(r["flagged"] is not False for r in answers)
    stamp = datetime.fromisoformat(rows[-1]["ts"].replace("Z", "+00:00"))
    return "Local log · all releases", [["Verified records", len(rows)], ["Answers", len(answers)],
           ["Failed answers", failed], ["Flagged", flagged], ["Last record", stamp.date().isoformat()]], (
           ["Review incomplete or flagged answers."] if failed or flagged else [])


def spending(b):
    base, trial = load(b / "o02/baseline.json"), load(b / "p03/summary.json")
    cost = number(base["total_usd"])
    check(base["release"] == trial["release"] == TRIAL and trial["preliminary_only"] is True
          and math.isclose(cost, number(trial["estimated_usd"])))
    results = trial["comparison"]
    check(len(results) == 7 and all(type(r[k]) is bool for r in results for k in ("B0", "B1")))
    return "Historical estimate · P03 trial", [["Estimated spend", f"$ {cost:.2f}"],
           ["Of expired $5 approval", f"{cost / 5:.1%}"], ["Recorded calls", number(base["calls"])],
           ["Baseline passed", f"{sum(r['B0'] for r in results)} / 7"],
           ["Agent passed", f"{sum(r['B1'] for r in results)} / 7"]], ["Trial authority expired. No further spend approved."]



def retrieval(b):
    k, s = [load(b / f"o06/verified/{name}.json") for name in ("keyword", "smoke")]
    check(k["release"] == s["release"] == TRIAL and k["digest"] == s["digest"])
    ranked, smoke = k["result"], s["result"]
    stats = ranked["overall"]
    recall = number(stats["recall@5"])
    hits, total = number(smoke["hits"]["hybrid"]["5"]), number(smoke["measured"])
    check(0 <= recall <= 1 and hits <= total and total > 0 and
          len(ranked["items"]) == 150 and stats["queries"] == ranked["counts"]["ranked"])
    return "O06 · offline trial", [["Keyword queries", number(stats["queries"])],
           ["Mean recall at 5", f"{recall:.1%}"], ["Unavailable targets", number(ranked["counts"]["unavailable"])],
           ["Hybrid smoke hits at 5", f"{hits} / {total}"],
           ["Golden vectors cached", len(smoke["golden_cached"])]], ["Full hybrid evaluation pending."]


def performance(b):
    root = b / "o07/final2"
    data = load(root / "chat/report.json")["result"]
    rows = []
    for key, label in [("1", "Solo"), ("4", "Four users"), ("10", "Ten users"), ("multi10", "Two tools · ten")]:
        values = data[key]
        samples = sorted(number(x) for x in values["samples_ms"])
        check(len(samples) == values["n"] and samples and
              number(values["p95_ms"]) == samples[math.ceil(.95 * len(samples))-1])
        rows.append([label, f"{number(values['p50_ms']):.0f} / {values['p95_ms']:.0f} ms"])
    log = AuditLog(root / "chat/audit")
    check((log.dir / "HEAD.json").exists() and not log.verify())
    answers = [r for _, _, r in log.records() if r["event"] == "answer"]
    check(len(answers) == sum(data[key]["n"] for key in ("1", "4", "10", "multi10"))
          and all(r["release_id"] == TRIAL for r in answers))
    failures = sum(not r["ok"] or r["flagged"] for r in answers)
    return "O07 · scripted p50 / p95", rows + [["Failed or flagged", failures]], (
        ["Check scripted failures."] if failures else [])


def pilot(b):
    data = load(b / "o03/final/review.json")
    check(data["simulation"] is True and data["sponsor_approval"] is False)
    rows = []
    for w in data["weeks"]:
        for field, label in [("adoption", "active"), ("success", "tasks passed")]:
            n, total = number(w[field]["n"]), number(w[field]["of"])
            check(n <= total)
            rows.append([f"Week {number(w['week'])} · {label}", f"{n} / {total}"])
    issues = Counter(i["priority"] for i in data["issues"] if i["status"] == "open")
    rows.append(["Open issues", sum(issues.values())])
    return "O03 · simulated only", rows, ([f"{issues['P0']} simulated P0 issue(s)."] if issues["P0"] else [])


def collect(build=BUILD, live=False, now=None):
    now = now or datetime.now(timezone.utc)
    sections = []
    for name, read in [("SQL health", lambda b: health(b, live, now)), ("Release", release),
                       ("Audit integrity", audit), ("Cost & evaluation", spending),
                       ("Retrieval", retrieval), ("Response time", performance), ("Pilot", pilot)]:
        try:
            label, rows, alerts = read(build)
        except Exception:
            label, rows, alerts = "Unavailable", [], ["Missing, inaccessible or inconsistent evidence."]
        sections.append(dict(name=name, label=label, rows=rows, alerts=alerts))
    return dict(checked=now.isoformat(timespec="seconds"), sections=sections)


class Assets(Base):
    needs_user = False

    def get(self, ext=None):
        ext = ext or "html"
        mime = {"html": "text/html", "css": "text/css", "js": "text/javascript"}[ext]
        self.set_header("Content-Type", mime + "; charset=utf-8")
        self.write((HERE / ("ops_dashboard." + ext)).read_bytes())


class Report(Base):
    async def get(self):
        if self.user != "operator":
            raise ChatError(403, "Operator access required.")
        self.send(await asyncio.to_thread(self.settings["reader"]))


def listen(reader, auth, port=0):
    sockets = tornado.netutil.bind_sockets(port, ADDRESS)
    port = sockets[0].getsockname()[1]
    app = tornado.web.Application([(r"/", Assets), (r"/ops\.(js|css)", Assets),
                                   (r"/api/sign-in", SignIn), (r"/api/sign-out", SignOut),
                                   (r"/api/report", Report)], reader=reader, auth=auth, port=port)
    server = tornado.httpserver.HTTPServer(app, max_body_size=MAX_BODY)
    server.add_sockets(sockets)
    return server, port


async def serve(live):
    auth = Auth(["operator"])
    server, port = listen(lambda: collect(live=live), auth)
    print(f"Private operator link http://{ADDRESS}:{port}/#code={auth.codes['operator']}", flush=True)
    try:
        await asyncio.Event().wait()
    finally:
        server.stop()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--sql", action="store_true", help="Read local SQL instead of archived O01")
    cli.add_argument("--check", action="store_true", help="Print aggregate JSON and exit")
    args = cli.parse_args()
    from tools.fixture_ci import local_only
    sys.addaudithook(local_only)
    if args.check:
        report = collect(live=args.sql)
        print(json.dumps(report, indent=2))
        sys.exit(int(any(s["label"] == "Unavailable" for s in report["sections"])))
    try:
        asyncio.run(serve(args.sql))
    except KeyboardInterrupt:
        pass
