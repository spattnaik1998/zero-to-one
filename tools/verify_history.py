"""Fingerprint all sealed selections through a given snapshot and their stored evidence."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from research_data.database import connect
from research_data.validator import CONTRACTS


def fingerprint(db, limit):
    def digest(query):
        h = hashlib.sha256()
        count = 0
        for row in db.execute(query,limit):
            h.update(json.dumps(tuple(row),default=str,ensure_ascii=True).encode()+b"\n")
            count += 1
        return dict(rows=count,sha256=h.hexdigest())

    db.timeout = 300
    if not db.execute("SELECT sealed_utc FROM ingest.snapshot WHERE snapshot_id=?",limit).fetchval():
        raise ValueError("Expected sealed snapshot")
    result = {"snapshots":digest("SELECT * FROM ingest.snapshot WHERE snapshot_id<=? ORDER BY snapshot_id"),
              "selections":digest("SELECT * FROM ingest.selection WHERE snapshot_id<=? ORDER BY snapshot_id,requested_id"),
              "parses":digest("""SELECT p.*,i.provider,i.logical_name,i.parameters,
                     HASHBYTES('SHA2_256',a.payload),a.content_hash
                     FROM ingest.parsed_asset p JOIN ingest.asset a ON a.asset_id=p.asset_id
                     JOIN ingest.source_input i ON i.input_id=a.input_id
                     WHERE p.parse_id IN (SELECT parse_id FROM ingest.selection WHERE snapshot_id<=?)
                     ORDER BY p.parse_id""")}
    for target in CONTRACTS:
        suffix = {"census_cell":",variable","ipo_stat":",measure","occupation_score":",dimension"}.get(target,"")
        result[target] = digest(f"""SELECT * FROM raw.{target}
            WHERE parse_id IN (SELECT parse_id FROM ingest.selection WHERE snapshot_id<=?)
            ORDER BY parse_id,row_no{suffix}""")
    return result


if __name__=="__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("snapshot",type=int)
    group = cli.add_mutually_exclusive_group(required=True)
    group.add_argument("--record",type=Path)
    group.add_argument("--compare",type=Path)
    args = cli.parse_args()
    with connect() as connection:
        actual = fingerprint(connection,args.snapshot)
    if args.record:
        with args.record.open("x") as f:
            json.dump(actual,f,indent=2)
    elif actual!=json.loads(args.compare.read_bytes()):
        raise ValueError("Historical evidence differs")
    print("Verified through",args.snapshot,actual["selections"],sum(actual[t]["rows"] for t in CONTRACTS))
