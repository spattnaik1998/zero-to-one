"""Operator-only, explicit, single-partition refresh for sealed research inputs."""
import argparse
import hashlib
import json
from dataclasses import asdict
from pathlib import Path

from . import economic_import, labor_import, market_import, providers, sec_import
from .database import connect
from .importer import Request, Source, LoadError, load
from .revisions import Revision, merge_csv
from .validator import Invalid, validate


def scope(db, snapshot):
    rows = db.execute("SELECT * FROM ingest.refresh_scope WHERE snapshot_id=? ORDER BY requested_id",
                      snapshot).fetchall()
    result = {f"{r.provider}/{r.logical_name}":r for r in rows}
    if not rows or len(rows)!=len(result):
        raise Invalid("missing_or_ambiguous_snapshot")
    return result


def parse(row, payload, *, allow_withdrawals=False):
    name, target = row.logical_name, row.destination
    digest = hashlib.sha256(payload).hexdigest()
    if target=="series_observation":
        records = economic_import.parser(name,row.provider,digest)(payload)
    elif target in ("sec_fact","sec_industry"):
        suffix = ".json" if target=="sec_fact" else ".csv"
        records = sec_import.source(Path(name+suffix),digest,None).parser(payload)
    elif target in market_import.PROVIDERS:
        records = market_import.parse(target,name,payload)
    elif target in labor_import.PROVIDERS:
        records = labor_import.parse(target,name,payload)
    else:
        raise Invalid("unsupported_partition")

    fields = {**market_import.KEYS,
              "employment":("soc",), "occupation_score":("soc","dimension"),
              "soc_link":("soc2010","soc2018"), "ai_exposure":("soc",),
              "sec_fact":("cik","accession","period_start","period_end","taxonomy","tag","unit"),
              "sec_industry":(), "series_observation":("observed_on",)}[target]
    seen = set()
    count = 0
    for count,record in enumerate(records,1):
        for fact in record if isinstance(record,list) else [record]:
            item = validate(target,fact)
            key = tuple(item[k].rstrip() if isinstance(item[k],str) else item[k] for k in fields)
            # Quarterly SIC is a filing projection without accession numbers.
            # Its source position distinguishes legitimate identical issuer rows.
            if fields and key in seen:
                raise Invalid("duplicate_business_key")
            seen.add(key)
        yield record
    if (count<row.source_rows and not allow_withdrawals) or (not count and digest!=row.content_hash.hex()):
        raise Invalid("coverage_loss")


def fallback(db, row, selected):
    if row.resolution!="fallback":
        if row.requested_provider!=row.provider:
            raise Invalid("provider_mismatch")
        return Request(selected,allow_empty=row.resolution=="empty")
    if row.provider!="BLS" or row.requested_provider!="FRED":
        raise Invalid("unsupported_fallback")
    rows = db.execute("SELECT logical_name,payload FROM ingest.refresh_empty "
                      "WHERE snapshot_id=? AND requested_id=? ORDER BY ordinal",
                      row.snapshot_id,row.requested_id).fetchall()
    if [r[0] for r in rows]!=[row.logical_name,"CUSR"+row.logical_name[4:]]:
        raise Invalid("fallback_history_missing")
    empty = [Source("FRED",name,"series_observation",
                    economic_import.parser(name,"FRED",hashlib.sha256(data).hexdigest()),
                    "economic-v1",fetch=lambda b=data:b,expected_rows=0,retained=True) for name,data in rows]
    return Request(empty[0],(empty[1],selected))


def refresh(db, parent, dataset, *, path=None, sha256=None, live=False, delta=False,
            allow_withdrawals=False, reparse=None):
    if sum((live,path is not None,reparse is not None))!=1 or (path is None and sha256):
        raise Invalid("choose_one_source")
    if (delta or allow_withdrawals) and path is None or (delta and allow_withdrawals):
        raise Invalid("reviewed_full_file_required")
    before = scope(db,parent)
    if dataset not in before:
        raise Invalid("unknown_dataset")
    row = before[dataset]
    if live and not providers.supported(row.provider,row.destination):
        raise Invalid("file_required")
    if reparse is not None and (not reparse or reparse==row.parser_version):
        raise Invalid("new_parser_version_required")
    if path is not None:
        if not sha256 or len(sha256)!=64:
            raise Invalid("digest_required")
        if Path(path).stem!=row.logical_name:
            raise Invalid("filename_mismatch")

    mode = "reparse" if reparse else "live" if live else "delta" if delta else "full"
    changes = Revision(row,mode,allow_withdrawals)

    def fetch():
        if reparse:
            return changes.payload(db)
        if live:
            return providers.download(row.provider,row.logical_name,row.destination)
        data = Path(path).read_bytes()
        if hashlib.sha256(data).hexdigest()!=sha256.lower():
            raise Invalid("source_changed")
        if delta:
            changes.delta = data
            return merge_csv(changes.payload(db),data,row.destination)
        return data

    selected = Source(row.provider,row.logical_name,row.destination,
                      lambda b:parse(row,b,allow_withdrawals=allow_withdrawals),
                      reparse or row.parser_version,params=json.loads(row.parameters),encoding=row.encoding_name,
                      media=row.media_type,fetch=fetch,retained=not live)
    request = fallback(db,row,selected)

    def check(db,run,parent):
        if row.destination=="sec_fact":
            db.execute("EXEC ingest.check_sec_refresh ?,?,?",run,parent,row.requested_id)

    revision = hashlib.sha256(b"".join(p.read_bytes() for p in sorted(
        Path(__file__).parent.glob("*.py")))).hexdigest()
    result = load(db,[request],revision=revision,mode="refresh",expected_parent=parent,
                  check_staged=check,revisions=changes)
    after = scope(db,result.snapshot_id)

    def mapping(r):
        return (r.requested_id,r.parse_id,r.resolution,r.reason)

    if before.keys()!=after.keys() or any(mapping(v)!=mapping(after[k])
                                           for k,v in before.items() if k!=dataset):
        raise RuntimeError("Unexpected snapshot scope after refresh")
    return dict(**asdict(result),parent=parent,dataset=dataset,unrelated_unchanged=len(before)-1,
                changed=mapping(row)!=mapping(after[dataset]),
                source_sha256=after[dataset].content_hash.hex(),revision=changes.summary)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--parent",type=int,required=True)
    action = cli.add_mutually_exclusive_group(required=True)
    action.add_argument("--list",action="store_true")
    action.add_argument("--dataset")
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--live",action="store_true")
    mode.add_argument("--file",type=Path)
    mode.add_argument("--reparse",metavar="PARSER_VERSION")
    cli.add_argument("--delta",action="store_true",help="Upsert dates from a reviewed series or price CSV")
    cli.add_argument("--allow-withdrawals",action="store_true",help="Permit absent keys in a reviewed full file")
    cli.add_argument("--sha256")
    args = cli.parse_args()
    try:
        with connect() as db:
            db.timeout=300
            if args.list:
                if args.file or args.live or args.sha256 or args.reparse or args.delta or args.allow_withdrawals:
                    cli.error("Listing takes no source")
                for key,r in scope(db,args.parent).items():
                    print(key,r.source_rows,"live/file" if providers.supported(r.provider,r.destination) else "file")
            else:
                print(json.dumps(refresh(db,args.parent,args.dataset,path=args.file,
                                         sha256=args.sha256,live=args.live,delta=args.delta,
                                         allow_withdrawals=args.allow_withdrawals,reparse=args.reparse),indent=2))
    except (Invalid,LoadError) as exc:
        cli.exit(1,str(exc)+"\n")


if __name__=="__main__":
    main()
