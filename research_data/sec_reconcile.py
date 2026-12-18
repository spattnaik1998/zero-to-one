"""Reconcile the complete retained SEC source population against a sealed snapshot."""
from datetime import date
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import sys

from .database import connect
from .sec_import import inventory
from .validator import CONTRACTS


def verify(snapshot):
    counts = {"sec_fact":0, "sec_industry":0, "empty":0}
    with connect() as db:
        db.timeout = 300
        inputs = db.execute("""
            SELECT i.logical_name,i.parse_id,i.content_hash,i.source_rows,i.destination,
                   HASHBYTES('SHA2_256',a.payload)
            FROM research.sec_input i JOIN ingest.parsed_asset p ON p.parse_id=i.parse_id
            JOIN ingest.asset a ON p.asset_id=a.asset_id WHERE i.snapshot_id=?
        """,snapshot).fetchall()
        index = {r[0]:tuple(r[1:]) for r in inputs}
        if len(inputs) != 278 or len(index) != 278:
            raise RuntimeError("SEC coverage mismatch")
        for source in inventory():
            parsed, digest, n, target, stored = index[source.name]
            payload = source.path.read_bytes()
            if not (digest == stored == hashlib.sha256(payload).digest()
                    and n == source.expected_rows and target == source.target):
                raise RuntimeError(f"Source mismatch: {source.name}")
            fields = CONTRACTS[target]
            columns = ",".join(f"[{k}]" for k in fields)
            cursor = db.execute(f"SELECT row_no,{columns} FROM raw.{target} WHERE parse_id=? ORDER BY row_no",parsed)
            for pos,(row,actual) in enumerate(zip(source.parser(payload),cursor,strict=True),1):
                expected = [pos]
                for key,kind in fields.items():
                    v = row[key]
                    if v is not None and kind.startswith("date"):
                        v = date.fromisoformat(v)
                    if v is not None and kind.startswith("decimal"):
                        v = Decimal(v)
                    expected.append(v)
                if tuple(expected) != tuple(actual):
                    raise ValueError(f"Field mismatch: {source.name} row {pos}")
                counts[target] += 1
            counts["empty"] += int(n == 0)
    return dict(snapshot=snapshot, assets=len(index),**counts)


if __name__ == "__main__":
    print(json.dumps(verify(int(sys.argv[1]))))
