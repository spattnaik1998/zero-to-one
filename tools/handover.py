"""O04 private rehearsal. No deployment actions or provider clients."""
import argparse
import csv
import hashlib
import json
import os
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
RELEASE = "r20261219-5832d88195"
ACTIVE = "r20261118-609abb4152"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def checked(path, digest):
    data = path.read_bytes()
    require(hashlib.sha256(data).hexdigest() == digest, f"Changed evidence {path}")
    return data


def write_csv(path, rows):
    with path.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def catalog():
    import pyodbc
    from contextlib import closing

    server = os.environ["COMPUTERNAME"]
    require(re.fullmatch(r"[\w-]+", server), "Invalid local machine")
    with closing(pyodbc.connect(
        f"DRIVER={{ODBC Driver 17 for SQL Server}};SERVER=lpc:{server};"
        "DATABASE=ZeroToOneResearch;Trusted_Connection=yes;Encrypt=yes;"
        "TrustServerCertificate=yes", timeout=5
    )) as db:
        cur = db.cursor()
        require(cur.execute("SELECT MAX(version) FROM dbo.schema_migrations").fetchval() == 10,
                "Review schema drift")
        require(cur.execute("SELECT snapshot_id FROM research.active_snapshot").fetchval() == 4,
                "Review snapshot drift")
        cur.execute("""SELECT c.TABLE_SCHEMA, c.TABLE_NAME, t.TABLE_TYPE, c.ORDINAL_POSITION,
            c.COLUMN_NAME, c.DATA_TYPE, c.CHARACTER_MAXIMUM_LENGTH, c.NUMERIC_PRECISION,
            c.NUMERIC_SCALE, c.DATETIME_PRECISION, c.IS_NULLABLE, c.COLUMN_DEFAULT
            FROM INFORMATION_SCHEMA.COLUMNS c JOIN INFORMATION_SCHEMA.TABLES t
            ON c.TABLE_SCHEMA=t.TABLE_SCHEMA AND c.TABLE_NAME=t.TABLE_NAME
            ORDER BY 1,2,4""")
        columns = [dict(zip([d[0] for d in cur.description], row)) for row in cur]
        cur.execute("""SELECT snapshot_id,requested_id,parse_id,provider,logical_name,destination,
            resolution,quality_status,freshness,source_rows,fact_count,owner_name
            FROM research.data_health ORDER BY requested_id OPTION (MAXDOP 1)""")
        rows = [dict(zip([d[0] for d in cur.description], row)) for row in cur]
    return columns, rows


def inventory(columns, rows, baseline):
    tables = {c["TABLE_NAME"] for c in columns if c["TABLE_SCHEMA"] == "raw"}
    require(len(columns) == 520 and len(tables) == 12, "Incomplete SQL catalog")
    expected = {int(r["requested_id"]): r for r in baseline}
    require(len(rows) == len(expected) == len({r["requested_id"] for r in rows}) == 356,
            "Missing or duplicate selections")
    for row in rows:
        origin = expected[row["requested_id"]]
        require(row["destination"] in tables and all(
            str(v if v is not None else "") == origin[k] for k, v in row.items()
        ), f"Review selection {row['requested_id']}")
    return Counter(row["provider"] for row in rows)


def data(out):
    baseline = checked(BUILD / "o01/detail.csv",
                       "d39b7e07083f8a621cd28b64d49ae28c6c05ee2981bc5666ba78a8fd16bfbed2")
    columns, rows = catalog()
    counts = inventory(columns, rows, csv.DictReader(baseline.decode("utf-8-sig").splitlines()))
    write_csv(out / "columns.csv", columns)
    write_csv(out / "datasets.csv", rows)
    print(len(columns), "columns", len(rows), "datasets", len(counts), "sources")



DECISIONS = {
    "DBA": "Loader and builder grants, backup custody, recovery time and loss targets",
    "Security": "SSO groups, revocation, operator segregation and incident response",
    "Privacy": "Provider endpoints, models, transfer, regions, terms and retention",
    "Finance": "Separate evaluation and pilot limits, warnings and stop authority",
    "Platform": "Hosting, TLS, secret custody, monitoring, on-call and audit retention",
    "Release manager": "Approved archive, trust anchor, rollback pair and smoke evidence",
    "Evaluation lead": "Question review, full B0/B1 evaluation, matched seal and gates",
    "Sponsor": "Roster, success thresholds, pilot dates and permission to enroll",
    "Service owner": "P05 remediation, legacy retirement, acceptance and sign-off",
}


def gaps(counts):
    require(len(counts) == 14 and sum(counts.values()) == 356, "Source coverage")
    items = [(source, n, "Data steward", "Usage rights, freshness and coverage")
             for source, n in sorted(counts.items())]
    items.extend(("", "", role, task) for role, task in DECISIONS.items())
    return [dict(source=source, datasets=n, role=role, decision=task, owner="", deputy="",
                 contact="", due_date="", approver="", decision_date="", evidence="",
                 status="PENDING") for source, n, role, task in items]


def recovery():
    stage = BUILD / "p02"
    hashes = json.loads(checked(stage / "evidence.json",
        "a9e1c9dfc404adbd0a171132d160f824e7f93f83bcc4db117b6f014703653d9f"))["files"]

    def read(name):
        return checked(stage / name, hashes[name]).decode("utf-8")

    require("schema 10 CHECKDB and full snapshot 4 fingerprint matched" in read("restore.log"),
            "Restore evidence missing")
    require(f"{RELEASE} recovered 5 verified answers" in read("replay.log"), "Replay missing")
    freeze = json.loads(read("p03/freeze.json"))
    require((freeze["release"], freeze["snapshot"]) == (RELEASE, 4), "Freeze drift")
    decision = json.loads(read("p03/decision.json"))
    require(decision["simulation"] is True and decision["promotion"] is False
            and decision["active_pilot"] is False, "Unexpected staging decision")
    return RELEASE


def links(path):
    targets = re.findall(r"\]\(([^)]+)\)", path.read_text(encoding="utf-8"))
    require(targets, "Empty checklist")
    for target in targets:
        file = (path.parent / target).resolve()
        require(file.is_relative_to(ROOT) and file.is_file() and file.stat().st_size,
                f"Missing or invalid link {target}")
    return len(targets)


def rehearse(out):
    pointer = BUILD / "releases/CURRENT"
    require(pointer.read_text().strip() == ACTIVE, "Active release changed")
    with (out / "datasets.csv").open(encoding="utf-8-sig") as stream:
        register = gaps(Counter(r["provider"] for r in csv.DictReader(stream)))
    write_csv(out / "register.csv", register)
    print(len(register), "pending assignments and approvals")
    report = dict(historical_replay=recovery(), active=ACTIVE, pending=len(register),
                  deployment="HOLD", rollback="KEEP CLOSED", sign_off="P05 pending")
    print("Historical restore, replay and rejected simulation verified")
    guide = out / "HANDOVER.md"
    guide.write_bytes((ROOT / "tools/HANDOVER.md.in").read_bytes())
    checks = out / "checks.json"
    checks.write_text(json.dumps(report, indent=2))
    report["links"] = links(guide)
    require(pointer.read_text().strip() == ACTIVE, "Active release changed during rehearsal")
    checks.write_text(json.dumps(report, indent=2))
    print(report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder")
    name = parser.parse_args().folder
    require(re.fullmatch("[A-Za-z0-9_-]+", name), "Use a new folder name under build")
    output = BUILD / name
    output.mkdir()
    data(output)
    rehearse(output)
