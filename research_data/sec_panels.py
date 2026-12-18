"""Persist verified SEC panels and verify a separate SQL round trip before commit."""
import hashlib
import json
import os
from pathlib import Path
import platform
import sys
import tempfile

import numpy as np
import pandas as pd

import panels
import thiel_common as tc
from .database import connect
from .sec_reader import current

ROOT = Path(__file__).resolve().parents[1]
COLUMNS = {
    "float_panel": "cik,company_name,report_year,period_end,float_usd",
    "financials": "cik,company_name,report_year,revenue,op_income,net_income,assets",
    "sic_codes": "cik,sic",
    "expense_tags": "cik,report_year,sm,rd",
}


def insert_rows(db, name, frame, build):
    cols = COLUMNS[name]
    sql = f"INSERT analytics.{name}(build_id,row_no,{cols}) VALUES ({','.join('?' for _ in range(len(frame.columns)+2))})"
    cursor = db.cursor()
    cursor.fast_executemany = True
    for start in range(0,len(frame),1000):
        rows = frame.iloc[start:start+1000].itertuples(index=False,name=None)
        cursor.executemany(sql, [(build, i, *(None if pd.isna(v) else v for v in row))
                                 for i,row in enumerate(rows,start+1)])


def check_roundtrip(db, build, expected, work):
    frames = {}
    for name, columns in COLUMNS.items():
        rows = db.execute(f"SELECT {columns} FROM analytics.{name} WHERE build_id=? ORDER BY row_no",build)
        keys = expected[name+".csv.gz"]["columns"]
        frames[name] = pd.DataFrame.from_records(rows.fetchall(), columns=keys)
        if name == "float_panel":
            frames[name]["end"] = frames[name]["end"].astype(str)
    rebuilt = panels.write(frames,work/"roundtrip")
    if rebuilt["files"] != expected:
        raise ValueError("SQL panel read-back failed: "+str([n for n in expected if expected[n]!=rebuilt["files"][n]]))


def persist(snapshot):
    if tc.SYNTHETIC or os.environ.get("THIEL_SEC_LEGACY") == "1":
        raise ValueError("Only SQL-backed research builds are eligible")
    os.environ["THIEL_SQL_SNAPSHOT"] = str(snapshot)
    reader = current()
    dependencies = {}
    frames = panels.build(dependencies)
    work = Path(tempfile.mkdtemp(prefix="sec-build-",dir=ROOT/"build"))
    print(work,flush=True)
    files = panels.write(frames,work/"generated")["files"]
    retained = json.loads((ROOT/"tests/retention_baseline.json").read_bytes())["files"]
    if set(frames)!=set(COLUMNS) or any(v["sha256"]!=retained["panels/"+k] for k,v in files.items()):
        raise ValueError("Generated panel hashes differ from the retained findings")
    codes = ["panels.py","thiel_common.py","research_data/sec_reader.py","research_data/sec_panels.py"]
    code = hashlib.sha256(b"".join((ROOT/p).read_bytes() for p in codes)).digest()
    env = hashlib.sha256(str((platform.python_version(),pd.__version__,np.__version__)).encode()).digest()
    params = json.dumps({"task":"SEC baseline","years":[2011,2025],"name_policy":"legacy-cp1252"})
    with connect() as db:
        db.timeout = 300
        db.execute("SET XACT_ABORT ON; SET NOCOUNT ON; BEGIN TRANSACTION")
        try:
            build = db.execute("""
                SELECT build_id FROM lineage.build WITH (UPDLOCK,HOLDLOCK)
                WHERE snapshot_id=? AND code_hash=? AND environment_hash=? AND parameters=?
            """,reader.snapshot_id,code,env,params).fetchval()
            if build is None:
                build = db.execute("""
                    INSERT lineage.build(snapshot_id,code_hash,environment_hash,parameters)
                    VALUES (?,?,?,?);
                    SELECT CAST(SCOPE_IDENTITY() AS bigint)
                """,reader.snapshot_id,code,env,params).fetchval()
                identifiers = sorted(set(tc.SUCCESSOR) | set(tc.SUCCESSOR.values()))
                db.execute("""
                    INSERT research.company(build_id,cik)
                    SELECT ?,cik FROM (
                        SELECT cik FROM research.sec_frame WHERE snapshot_id=?
                        UNION SELECT cik FROM research.sec_classification WHERE snapshot_id=?
                        UNION SELECT CONVERT(bigint,value) FROM OPENJSON(?)
                    ) companies
                """,build,snapshot,snapshot,json.dumps(identifiers))
                for old,new in tc.SUCCESSOR.items():
                    db.execute("UPDATE research.company SET successor_cik=? WHERE build_id=? AND cik=?",new,build,old)
                for name, frame in frames.items():
                    insert_rows(db,name,frame,build)
                    artifact = name+".csv.gz"
                    db.execute("INSERT lineage.artifact VALUES (?,?,?,?)",build,artifact,
                               bytes.fromhex(files[artifact]["sha256"]),len(frame))
                    for requested in dependencies[name]:
                        db.execute("INSERT lineage.dependency VALUES (?,?,?,?,?)",build,artifact,
                                   snapshot,requested,"panels.build / "+name+" / 2011-2025")
            check_roundtrip(db,build,files,work)
            db.execute("COMMIT TRANSACTION")
        except BaseException:
            db.execute("IF XACT_STATE()<>0 ROLLBACK TRANSACTION")
            raise
    report = dict(build_id=build,snapshot_id=snapshot,files=files,
                  dependencies={name:len(ids) for name,ids in dependencies.items()})
    (work/"result.json").write_text(json.dumps(report,indent=2))
    return report


if __name__ == "__main__":
    print(json.dumps(persist(int(sys.argv[1])),indent=2))
