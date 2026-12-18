"""Compare SQL payloads and every projected field with retained bytes."""
import hashlib
import json
from pathlib import Path
import sys
from decimal import Decimal

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from research_data.market_import import inventory
from research_data.database import connect
from research_data.validator import validate


def verify(snapshot):
    sources = inventory()
    counts = {}
    with connect() as db:
        rows = db.execute("""SELECT i.logical_name,i.parse_id,i.source_rows,i.content_hash,
            HASHBYTES('SHA2_256',a.payload),i.provider,i.destination
            FROM research.market_input i JOIN ingest.parsed_asset p ON p.parse_id=i.parse_id
            JOIN ingest.asset a ON a.asset_id=p.asset_id WHERE i.snapshot_id=?""",snapshot).fetchall()
        index = {r[0]:tuple(r[1:]) for r in rows}
        if len(rows)!=len(sources) or len(index)!=len(rows):
            raise ValueError("Unexpected inventory")
        for s in sources:
            parsed,n,digest,stored,provider,target = index[s.name]
            payload = s.path.read_bytes()
            if (n!=s.expected_rows or digest!=stored or digest!=hashlib.sha256(payload).digest()
                    or provider!=s.provider or target!=s.target):
                raise ValueError(s.name)
            key = {"ipo_stat":"measure","census_cell":"variable"}.get(target)
            order = "row_no"+(", "+key if key else "")
            cursor = db.execute(f"SELECT * FROM research.{target} WHERE snapshot_id=? "
                                f"AND parse_id=? ORDER BY {order}",snapshot,parsed)
            count = 0
            for pos, group in enumerate(s.parser(payload),1):
                for fact in sorted(group,key=lambda r:r[key]) if key else [group]:
                    row = cursor.fetchone()
                    if not row or row.row_no!=pos:
                        raise ValueError((s.name,pos))
                    for k,v in validate(target,fact).items():
                        got = getattr(row,k)
                        if isinstance(got,Decimal) and v is not None:
                            v = Decimal(v)
                        if hasattr(got,"isoformat"):
                            got = got.isoformat()
                        if got!=v:
                            raise ValueError((s.name,pos,k))
                    count += 1
            if cursor.fetchone():
                raise ValueError("Unexpected extra row")
            counts[provider] = counts.get(provider,0)+count
    return dict(snapshot=snapshot, assets=len(rows), facts=counts)


if __name__=="__main__":
    print(json.dumps(verify(int(sys.argv[1]))))
