"""Run with python -m research_data.design.verify on a version 1 development catalog."""
from pathlib import Path
import hashlib
import json

from research_data.database import connect

DDL = Path(__file__).resolve().parents[1] / "sql/migrations/0002_research_schema.sql"
SETUP = """
INSERT ingest.run(mode,state,code_revision) VALUES ('cache','validated','test'),('cache','validated','test2');
INSERT ingest.source_input(provider,request_key,logical_name,parameters)
VALUES ('FRED',0x01,'requested','{}'),('BLS',0x02,'fallback','{}');
INSERT ingest.asset(input_id,content_hash,payload,media_type)
VALUES (2,HASHBYTES('SHA2_256',0x01),0x01,'text/csv'),(2,HASHBYTES('SHA2_256',0x02),0x02,'text/csv');
INSERT ingest.parsed_asset(asset_id,parser_version,encoding_name,source_rows)
VALUES (1,'1','utf8',1),(2,'1','utf8',1);
INSERT raw.series_observation(parse_id,row_no,series_id,observed_on,value_token,amount)
VALUES (1,1,'CPI','20250101','1',1),(2,1,'CPI','20250101','2',2);
INSERT ingest.snapshot(run_id) VALUES (1),(2);
INSERT ingest.selection(snapshot_id,requested_id,parse_id,resolution,reason)
VALUES (1,1,1,'fallback','empty primary'),(2,1,2,'fallback','revision');
UPDATE ingest.snapshot SET sealed_utc=SYSUTCDATETIME(),manifest_hash=CONVERT(binary(32),snapshot_id);
INSERT lineage.build(snapshot_id,code_hash,environment_hash,parameters) VALUES (1,0x01,0x02,'{}');
INSERT lineage.artifact(build_id,output_path,content_hash) VALUES (1,'h6',0x01);
INSERT lineage.dependency VALUES (1,'h6',1,1,'all');
"""
CASES = {
    "duplicate payload": ("INSERT ingest.asset(input_id,content_hash,payload,media_type) SELECT input_id,content_hash,payload,media_type FROM ingest.asset WHERE asset_id=1", 2627),
    "wrong hash": ("INSERT ingest.asset(input_id,content_hash,payload,media_type) VALUES(1,0x09,0x01,'test')", 547),
    "missing parent": ("INSERT ingest.acquisition(run_id,asset_id) VALUES (1,999)", 547),
    "duplicate date": ("INSERT raw.series_observation(parse_id,row_no,series_id,observed_on,value_token,amount) VALUES(1,2,'CPI','20250101','2',2)", 2627),
    "missing value flag": ("INSERT raw.series_observation(parse_id,row_no,series_id,observed_on,value_token) VALUES(1,2,'CPI','20250102','.')", 547),
    "sealed mapping": ("DELETE ingest.selection WHERE snapshot_id=2", 51002),
    "unsealed build": ("INSERT ingest.run(mode,state,code_revision) VALUES ('cache','loading','t'); INSERT ingest.snapshot(run_id) VALUES (3); INSERT lineage.build(snapshot_id,code_hash,environment_hash,parameters) VALUES(3,0x01,0x02,'{}')", 51006),
    "invalid direct": ("INSERT ingest.run(mode,state,code_revision) VALUES ('cache','loading','t'); INSERT ingest.snapshot(run_id) VALUES (3); INSERT ingest.selection(snapshot_id,requested_id,parse_id,resolution) VALUES (3,1,1,'direct')", 51003),
    "empty seal": ("INSERT ingest.run(mode,state,code_revision) VALUES ('cache','validated','t'); INSERT ingest.snapshot(run_id,sealed_utc,manifest_hash) VALUES (3,SYSUTCDATETIME(),0x04)", 51005),
    "unseal": ("UPDATE ingest.snapshot SET sealed_utc=NULL,manifest_hash=NULL WHERE snapshot_id=1", 51004),
    "cross snapshot": ("UPDATE lineage.dependency SET snapshot_id=2 WHERE build_id=1", 547),
}


def verify():
    import pyodbc
    ddl = DDL.read_text(encoding="utf8")
    results = {"sha256": hashlib.sha256(ddl.encode()).hexdigest(), "rejected": []}
    with connect() as db:
        def check_catalog():
            tables = db.execute("SELECT SCHEMA_NAME(schema_id),name FROM sys.tables WHERE is_ms_shipped=0")
            assert list(map(tuple,tables)) == [('dbo','schema_migrations')]
            assert db.execute("SELECT MAX(version) FROM dbo.schema_migrations").fetchval() == 1

        check_catalog()
        for label, (statement, number) in {"revision replay": ("",0), **CASES}.items():
            db.execute("BEGIN TRANSACTION")
            try:
                db.execute(ddl)
                db.execute(SETUP)
                if not number:
                    rows = db.execute("SELECT snapshot_id,provider,amount FROM research.economic_indicator ORDER BY snapshot_id")
                    assert list(map(tuple,rows)) == [(1,'BLS',1),(2,'BLS',2)]
                    for key, view in [('tables','tables'),('foreign_keys','foreign_keys'),('views','views'),('triggers','triggers')]:
                        results[key] = db.execute(f"SELECT COUNT(*) FROM sys.{view} WHERE is_ms_shipped=0 AND name<>'schema_migrations'").fetchval()
                    continue
                try:
                    db.execute(statement)
                except pyodbc.Error as error:
                    if f"({number})" not in str(error):
                        raise
                    results["rejected"].append(label)
                else:
                    raise AssertionError(label)
            finally:
                db.execute("IF XACT_STATE() <> 0 ROLLBACK TRANSACTION")
        check_catalog()
        results["catalog_after_rollback"] = 1
    return results


if __name__ == "__main__":
    print(json.dumps(verify(), indent=2))

