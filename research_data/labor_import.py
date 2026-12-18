"""Import the retained OEWS, SOC, O*NET and AIOE vintage."""
import csv
from dataclasses import asdict
from decimal import Decimal
import hashlib
import io
import json
from pathlib import Path
import re

import pandas as pd

from .database import connect
from .importer import Source, Request, load
from .validator import Invalid, validate

ROOT = Path(__file__).resolve().parents[1]
PROVIDERS = {"employment":"OEWS", "soc_link":"SOC", "occupation_score":"ONET", "ai_exposure":"AIOE"}
DIMENSIONS = ("automation","computer","repetitive")
YEARS = {2014:2010, 2022:2018, 2025:2018}
ARCHIVES = {f"national_{y}":[f"oesm{y%100}nat.zip"] for y in YEARS}
ARCHIVES.update(soc_2010_2018=["soc_2010_to_2018_crosswalk.xlsx"],
                onet_scores=["Work Activities 30_1.txt","Work Context 30_1.txt"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def soc(code):
    if not re.fullmatch(r"[0-9]{2}-[0-9]{4}", code):
        raise Invalid("invalid_soc")
    return code


def parse(target, name, payload):
    if target=="ai_exposure":
        data = pd.read_excel(io.BytesIO(payload), sheet_name="Appendix A", dtype={"SOC Code":str})
        for code, score in zip(data["SOC Code"],data.AIOE,strict=True):
            yield dict(soc=soc(code), score=str(float(score)))
        return
    for row in csv.DictReader(io.StringIO(payload.decode("utf-8-sig"),newline="")):
        if target=="employment":
            year = int(name[-4:])
            if int(row["emp"])<0 or (row["wage"] and Decimal(row["wage"])<0):
                raise Invalid("negative_estimate")
            yield dict(survey_year=year,soc_edition=YEARS[year],soc=soc(row["occ_code"]),
                       title=row["title"],employment=int(row["emp"]),annual_wage=row["wage"] or None)
        elif target=="soc_link":
            yield dict(soc2010=soc(row["soc2010"]),soc2018=soc(row["soc2018"]))
        elif target=="occupation_score":
            if any(not 1<=Decimal(row[k])<=5 for k in DIMENSIONS):
                raise Invalid("score_range")
            yield [dict(soc=soc(row["soc"]),dimension=k,score=row[k]) for k in DIMENSIONS]
        else:
            raise Invalid("unknown_target")


def source(record, archives):
    path = ROOT/record["relative_path"]
    target = record["destination"].split(".")[1]

    def checked(payload):
        if hashlib.sha256(payload).hexdigest()!=record["sha256"]:
            raise Invalid("source_changed")
        return parse(target,path.stem,payload)

    params = {f"archive_{i}":archives[k]["sha256"] for i,k in enumerate(ARCHIVES.get(path.stem,[]))}
    return Source(PROVIDERS[target],path.stem,target,checked,"labor-v1",path,params=params,
                  media=XLSX if target=="ai_exposure" else "text/csv",expected_rows=int(record["source_count"]))


def inventory():
    with (ROOT/"docs/stage22-inputs.csv").open(encoding="utf-8-sig") as f:
        records = list(csv.DictReader(f))
    names = {k for group in ARCHIVES.values() for k in group}
    archives = {Path(r["relative_path"]).name:r for r in records if r["destination"]=="ingest.asset"
                and Path(r["relative_path"]).name in names}
    sources = [source(r,archives) for r in records if r["destination"] in {"raw."+k for k in PROVIDERS}]
    if len(sources)!=6 or {s.name for s in sources}!=set(ARCHIVES)|{"AIOE_DataAppendix"}:
        raise Invalid("inventory_incomplete")
    return sources, archives


def preflight(sources):
    seen = set()
    for s in sources:
        n = 0
        for n,group in enumerate(s.parser(s.path.read_bytes()),1):
            for item in group if isinstance(group,list) else [group]:
                r = validate(s.target,item)
                key = (s.name,r.get("soc"),r.get("dimension"),r.get("soc2010"),r.get("soc2018"))
                if key in seen:
                    raise Invalid("duplicate_labor_key")
                seen.add(key)
        if n!=s.expected_rows:
            raise Invalid("unexpected_count")
    return len(seen)


def archive(db, archives, revision):
    # Acquisition only. These are upstream evidence, not additional analytical observations.
    run = db.execute("EXEC ingest.begin_run 'manual',?", revision).fetchval()
    for name, record in archives.items():
        content = (ROOT/record["relative_path"]).read_bytes()
        if hashlib.sha256(content).hexdigest()!=record["sha256"]:
            raise Invalid("archive_changed")
        media = {".zip":"application/zip",".xlsx":XLSX,".txt":"text/plain"}[Path(name).suffix]
        db.execute("EXEC ingest.capture ?,?,?,?,?,?,NULL",run,"LaborArchive",name,"{}",content,media).fetchone()
    db.execute("UPDATE ingest.run SET state='validated',ended_utc=SYSUTCDATETIME() WHERE run_id=?",run)
    return run


if __name__=="__main__":
    sources, archives = inventory()
    print("Validated",preflight(sources),"facts")
    revision = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    with connect() as db:
        db.timeout = 300
        db.execute("BEGIN TRANSACTION")
        try:
            archive_run = archive(db,archives,revision)
            db.execute("COMMIT TRANSACTION")
        except BaseException:
            db.execute("IF XACT_STATE()<>0 ROLLBACK TRANSACTION")
            raise
        result = load(db,[Request(s) for s in sources],revision=revision)
        print(json.dumps(dict(archive_run=archive_run,**asdict(result))))
