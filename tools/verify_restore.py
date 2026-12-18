"""Read-only verification against the Stage 2.9.1 recovery record."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from research_data import database
from research_data.economic_reader import EconomicReader
from research_data.sec_reader import SecReader
from verify_history import fingerprint


def verify(package,history):
    reference = json.loads((package/"database.json").read_bytes())
    database.DATABASE = "ZeroToOneResearch_RestoreTest"
    with database.connect() as db:
        db.timeout = 300
        tables = db.execute("SELECT QUOTENAME(SCHEMA_NAME(schema_id))+'.'+QUOTENAME(name) "
                            "FROM sys.tables WHERE is_ms_shipped=0").fetchall()
        counts = {t:db.execute(f"SELECT COUNT_BIG(*) FROM {t}").fetchval() for t, in tables}
        if counts!=reference["tables"]:
            raise ValueError("Table count mismatch")
        applied = [tuple(r) for r in db.execute("SELECT version,filename,checksum_sha256 "
                                                "FROM dbo.schema_migrations ORDER BY version")]
        if applied!=[m[:3] for m in database.scripts()[:6]]:
            raise ValueError("Migration checksum mismatch")
        assets = {i:d.hex() for i,d in db.execute(
            "SELECT asset_id,HASHBYTES('SHA2_256',payload) FROM ingest.asset")}
        if assets!={r["asset_id"]:r["sha256"].lower() for r in reference["assets"]}:
            raise ValueError("Source checksum mismatch")
        if fingerprint(db,4)!=json.loads(history.read_bytes()):
            raise ValueError("Historical fingerprint mismatch")
    def lookups():
        e = EconomicReader(4).series("OPHNFB")
        f = SecReader(4).frame("EntityPublicFloat","CY2014Q1I",tax="dei")
        if e.empty or f.empty:
            raise ValueError("Missing recovery lookup")
        return e,f
    econ,sec = lookups()
    database.DATABASE = "ZeroToOneResearch"
    current_e,current_s = lookups()
    if not econ.equals(current_e) or not sec.equals(current_s):
        raise ValueError("Lookup differs from primary")
    return dict(tables=len(counts),assets=len(assets),migrations=len(applied),snapshot=4,
                economic_rows=len(econ),sec_rows=len(sec),fingerprints="matched")


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("package",type=Path)
    cli.add_argument("history",type=Path)
    args=cli.parse_args()
    print(json.dumps(verify(args.package,args.history)))
