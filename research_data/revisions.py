"""Reconcile logical facts while keeping complete, immutable partition versions."""
from collections import Counter
import csv
from datetime import date
from decimal import Decimal
import hashlib
import io

from .importer import encode
from .market_import import KEYS
from .validator import Invalid

IDENTITY = {**KEYS,
    "series_observation": ("series_id","observed_on"),
    "sec_fact": ("cik","accession","period_start","period_end","taxonomy","tag","unit"),
    "sec_industry": ("cik","filing_quarter"),
    "employment": ("survey_year","soc_edition","soc"),
    "soc_link": ("soc2010","soc2018"),
    "occupation_score": ("soc","dimension"),
    "ai_exposure": ("soc",)}


def merge_csv(original, delta, target):
    """Upsert dated observations. Absence in a delta never means withdrawal."""
    def read(data):
        rows = csv.reader(io.StringIO(data.decode("utf-8-sig"),newline=""),strict=True)
        columns = tuple(next(rows,()))
        allowed = [("date","value")] if target=="series_observation" else [
            ("Date","Close"),("date","close"),("date","close","ticker","source")]
        if target not in ("series_observation","price") or columns not in allowed:
            raise Invalid("unsupported_delta")
        values = {}
        for r in rows:
            if len(r)!=len(columns) or date.fromisoformat(r[0]).isoformat()!=r[0]:
                raise Invalid("invalid_delta_row")
            key = (r[2] if len(r)==4 else "",r[0])
            if key in values:
                raise Invalid("duplicate_business_key")
            values[key] = r
        return columns,values

    columns, old = read(original)
    header, updates = read(delta)
    if columns!=header or not updates:
        raise Invalid("invalid_delta")
    if all(old.get(k)==v for k,v in updates.items()):
        return original
    keys = list(old)
    descending = len(keys)>1 and keys[0]>keys[-1]
    old.update(updates)
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(columns)
    writer.writerows(old[k] for k in sorted(old,reverse=descending))
    return buf.getvalue().encode()


def scalar(v):
    if isinstance(v,date):
        return v.isoformat()
    if isinstance(v,Decimal):
        # Avoid decimal.normalize(), which can round beyond the context precision.
        text = format(v,"f")
        return text.rstrip("0").rstrip(".") if "." in text else text
    return v


def index(rows,target):
    result = {}
    occurrences = Counter()
    for row in rows:
        fact = {k:scalar(v) for k,v in row.items() if k not in ("parse_id","row_no")}
        identity = {k:fact[k] for k in IDENTITY[target]}
        if target=="sec_industry":
            # Quarterly projections lack accession numbers. Preserve multiplicity.
            key = encode(identity)
            occurrences[key]+=1
            identity["issuer_occurrence"] = occurrences[key]
        key = encode(identity)
        if key in result:
            raise Invalid("duplicate_business_key")
        result[key] = (identity,fact)
    return result


def reconcile(before, after):
    changes = []
    same = 0
    for k in sorted(before.keys()|after.keys()):
        identity = (before.get(k) or after[k])[0]
        old = before[k][1] if k in before else None
        new = after[k][1] if k in after else None
        if old==new:
            same+=1
            continue
        kind = "added" if old is None else "withdrawn" if new is None else "revised"
        changes.append(dict(kind=kind,identity=identity,before=old,after=new))
    return same,changes


class Revision:
    def __init__(self,row,mode,allow_withdrawals=False):
        self.row = row
        self.mode = mode
        self.allow_withdrawals = allow_withdrawals
        self.delta = None
        self.summary = {}

    def payload(self,db):
        return db.execute("EXEC ingest.revision_base ?,?,1",self.row.snapshot_id,
                          self.row.requested_id).fetchval()

    def identical(self,version,payload):
        return version==self.row.parser_version and hashlib.sha256(payload).digest()==self.row.content_hash

    def facts(self,db,snapshot):
        cur = db.execute("EXEC ingest.revision_base ?,?,0",snapshot,self.row.requested_id)
        fields = [col[0] for col in cur.description]
        return index((dict(zip(fields,r)) for r in cur),self.row.destination)

    def reuse(self,db,run,received):
        r = self.row
        db.execute("EXEC ingest.reuse_selection ?,?,?,?,?,?",run,r.snapshot_id,r.requested_id,
                   r.content_hash,r.parser_version,received)
        unchanged = r.source_rows
        if r.destination in ("ipo_stat","occupation_score","census_cell"):
            unchanged = len(self.facts(db,r.snapshot_id))
        self.save(db,run,r.snapshot_id,unchanged,[])

    def record(self,db,run,snapshot):
        same,changes = reconcile(self.facts(db,self.row.snapshot_id),self.facts(db,snapshot))
        if not self.allow_withdrawals and any(c["kind"]=="withdrawn" for c in changes):
            raise Invalid("withdrawal_requires_review")
        self.save(db,run,snapshot,same,changes)

    def save(self,db,run,snapshot,unchanged,changes):
        counts = Counter(c["kind"] for c in changes)
        self.summary = dict(unchanged=unchanged,added=counts["added"],revised=counts["revised"],
                            withdrawn=counts["withdrawn"],mode=self.mode)
        db.execute("EXEC ingest.record_revision ?,?,?,?,?,?,?,?",run,self.row.snapshot_id,
                   snapshot,self.row.requested_id,self.mode,self.delta,unchanged,encode(changes))
