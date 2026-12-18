"""Read-only parser compatibility check on all selected SQL payloads."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from research_data.database import connect
from research_data.refresh import parse, scope, fallback
from research_data.importer import Source


def check(snapshot):
    counts = Counter()
    total = 0
    with connect() as db:
        inputs = scope(db,snapshot)
        for key,row in inputs.items():
            payload = db.execute("""SELECT a.payload FROM ingest.parsed_asset p
                JOIN ingest.asset a ON a.asset_id=p.asset_id WHERE p.parse_id=?""",row.parse_id).fetchval()
            if hashlib.sha256(payload).digest()!=row.content_hash:
                raise ValueError(f"Checksum mismatch for {key}")
            if row.resolution=="fallback":
                fallback(db,row,Source(row.provider,row.logical_name,row.destination,None,row.parser_version))
            count = sum(1 for _ in parse(row,payload))
            if count!=row.source_rows:
                raise ValueError(f"Unexpected coverage for {key}")
            counts[row.provider]+=1
            total+=count
    return dict(snapshot=snapshot,inputs=len(inputs),rows=total,providers=counts)


if __name__=="__main__":
    print(json.dumps(check(int(sys.argv[1]))))
