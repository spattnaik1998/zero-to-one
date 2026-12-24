"""O05. Audit the retained P03 trial build without regenerating publication data."""
import ast
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
TRIAL = ROOT / "build/p03"
REL = TRIAL / "releases/r20261220-f8b06501ca"
WORK = TRIAL / "research"
OUT = WORK / "output"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cells(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.reader(f))


def flatten(value, prefix):
    if isinstance(value, dict):
        for key, item in value.items():
            if key != "_provenance":
                yield from flatten(item, f"{prefix}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from flatten(item, f"{prefix}[{index}]")
    else:
        yield prefix, str(value)


def differences(left, right):
    if left.suffix == ".json":
        a, b = (dict(flatten(read(p), p.name)) for p in (left, right))
        require(a.keys() == b.keys(), left.name)
        return [(key, a[key], b[key]) for key in a if a[key] != b[key]]
    a, b = cells(left), cells(right)
    require(a[0] == b[0] and len(a) == len(b), left.name)
    result = []
    for n, (x, y) in enumerate(zip(a[1:], b[1:]), 2):
        for column, old, new in zip(a[0], x, y, strict=True):
            if old != new:
                result.append((f"{left.name} row {n} {column}", old, new))
    return result


def exceptions():
    expected = cells(ROOT / "docs/retention-differences.csv")[1:]
    changed = [name for name, info in read(WORK / "validation.json")["artifacts"].items()
               if info["publication"] == "changed" and name.endswith((".csv", ".json"))]
    actual = [row for name in changed for row in differences(ROOT / "output" / name, OUT / name)]
    require(len(actual) == 163 and Counter(actual) == Counter(map(tuple, expected)),
            f"Changed exceptions ({len(actual)}): {list(Counter(actual)-Counter(map(tuple,expected)))[:2]}")
    return dict(fields=Counter(x.split(".")[0] for x, _, _ in actual), differences=actual)


def encoding():
    tree = ast.parse((ROOT / "thiel_common.py").read_text(encoding="utf8"))
    expr = next(n.value.args[0] for n in tree.body if isinstance(n, ast.Assign)
                and getattr(n.targets[0], "id", "") == "_ETP")
    pattern = re.compile(ast.literal_eval(expr), re.I)
    inputs = read(REL / "lineage.json")["snapshot"]["inputs"].values()
    hashes = {v["name"]: v["sha256"] for v in inputs}
    changes = []
    for year in range(2011, 2026):
        for q in range(1, 5):
            name = f"dei_EntityPublicFloat_USD_CY{year}Q{q}I"
            path = ROOT / "data/raw/sec" / (name + ".json")
            require(sha(path) == hashes[name], name)
            raw = path.read_bytes()
            old, new = (json.loads(raw.decode(codec))["data"] for codec in ("cp1252", "utf8"))
            for a, b in zip(old, new, strict=True):
                if 0 < a["val"] < 6e12:
                    flags = [bool(pattern.search(x.get("entityName") or "")) for x in (a, b)]
                    if flags[0] != flags[1]:
                        changes.append(dict(frame=name, cik=a["cik"], cp1252_excluded=flags[0],
                                            utf8_excluded=flags[1]))
    require(any(x["cik"] == 1761325 for x in changes), "Expected sensitivity missing")
    return dict(frames=60, changes=changes)



def sql():
    sys.path.insert(0, str(ROOT))
    from tools.capture_lineage import inventory
    stored = read(REL / "lineage.json")["snapshot"]
    require(inventory(4) == stored, "Live selection or payload drift")
    return dict(snapshot=4, selections=len(stored["inputs"]), schema=stored["schema"])


def citations():
    require(sha(REL / "manifest.json") ==
            "81d16b9859fe22725fac3a245e7456ed503a1b1d924de8701613e8b7c7dc0826", "Trial manifest drift")
    for name, record in read(REL / "manifest.json")["files"].items():
        require(sha(REL / name) == record["sha256"], name)
    line = read(REL / "lineage.json")
    require(line == read(WORK / "lineage.json") and line["snapshot"]["id"] == 4, "Wrong lineage")
    require(sha(WORK / "validation.json") == line["validation"], "Validation drift")
    for name, digest in line["traces"].items():
        require(sha(WORK / name) == digest, name)
    for name, record in line["artifacts"].items():
        require(sha(OUT / name) == record["sha256"], name)
        for job in record["jobs"]:
            require(line["jobs"][job] and set(line["jobs"][job]) <= line["snapshot"]["inputs"].keys(), job)
    notes = {n["id"]: n["chapter"] for n in map(json.loads, (REL / "notes_chunks.jsonl").read_bytes().splitlines())}
    claims = read(REL / "claims_registry.json")
    baseline = read(ROOT / "tests/retention_baseline.json")["verdicts"]
    require(Counter(c["id"] for c in claims) == Counter(f"H{i}" for i in range(1, 10)), "Claim IDs")
    index = {}
    for c in claims:
        h = c["id"]
        require(all(notes[n] in c["chapters"] for n in c["note_ids"]), h + " notes")
        if h == "H9":
            require(c["status"] == "untested" and c["verdict"] is None, h)
            continue
        require(c["status"] == "final" and c["verdict"] == baseline[h[1:]], h)
        summary = c["summary"].removeprefix("output/")
        require(set(c["summary_keys"]) <= read(OUT / summary).keys(), summary)
        paths = [summary] + [f"tables/{t}.csv" for t in c["tables"]]
        paths += [f"figures/{f}.{ext}" for f in c["figures"] for ext in ("pdf", "png")]
        for name in paths:
            require(h in line["artifacts"][name]["jobs"], name)
        index[h] = dict(verdict=c["verdict"], inputs=line["jobs"][h], artifacts=paths, notes=c["note_ids"])
    for key, catalog in [("tables", "schema_cards"), ("figures", "figures")]:
        require(Counter((c["id"], name) for c in claims for name in c[key]) ==
                Counter((row["hypothesis"], row["name"]) for row in read(REL / (catalog + ".json"))), key)
    return dict(hypotheses=index, artifacts=len(line["artifacts"]),
                note_links=sum(len(c["note_ids"]) for c in claims), recipes=line["recipes"])


def impact():
    runs = []
    for directory in (ROOT / "output", OUT):
        h3 = read(directory / "h3_summary.json")
        tables = directory / "tables"
        leaders = cells(tables / "h3b_leader_persistence.csv")
        counts = Counter(row[-1] for row in leaders[1:] if row[-2] == "True")
        require((counts["still leader"], sum(counts.values())) == (734, 972), "Dominant cohort")
        dominant = next(r for r in h3["leaders_by_type"] if r["dominant"] == "True")
        require(round(100 * counts["still leader"] / sum(counts.values()), 1)
                == dominant["still leader"], "Leader rate")
        slopes = {f"{period}|k={k}": [round(float(s), 3), round(float(se), 3)]
                  for period, k, s, se, _ in cells(tables / "h3a_mean_reversion.csv")[1:]}
        for key, pair in h3["reversion_slopes"].items():
            require(slopes[key] == pair, key)
        h8 = read(directory / "h8_summary.json")
        growth = {}
        for kind in ("computer", "automation", "repetitive"):
            key = "quintiles_" + kind
            header, *rows = cells(tables / ("h8b_" + key + ".csv"))
            values = {q: dict(zip(header[1:], map(float, nums), strict=True)) for q, *nums in rows}
            require(values == h8[key] and len(values) == 5, key)
            growth[kind] = {q: row["emp_growth_pct_yr"] for q, row in values.items()}
        require(max(growth["computer"], key=growth["computer"].get) == "Q5 (most)", "H8 ranking")
        runs.append(dict(leaders=counts, rate=dominant["still leader"], growth=growth))
    return dict(publication=runs[0], replay=runs[1])


if __name__ == "__main__":
    check, destination = sys.argv[1:]
    result = {"impact": impact, "exceptions": exceptions, "encoding": encoding, "citations": citations, "sql": sql}[check]()
    with Path(destination).open("x", encoding="utf8") as stream:
        json.dump(result, stream, indent=2)
    print(check, "verified")
