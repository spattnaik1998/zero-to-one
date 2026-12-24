"""O06 local trial diagnostics. Never generates vectors or promotes a release."""
import json
import math
import re
import sys
from collections import Counter
from dataclasses import asdict
from pathlib import Path

if __name__ == "__main__":
    def offline(event, args):
        if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto"}:
            raise RuntimeError("Offline audit")
    sys.addaudithook(offline)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import duckdb
import numpy as np

from rag.analysis import recipes
from rag.eval import golden, retrieval_smoke
from rag.ingest.embed import _key
from rag.release import Release
from rag.tools.toolset import Toolset
from tools.research_audit import REL, ROOT, TRIAL, read, require, sha

DIGEST = "2670cb3063058496bf687991a44c3868aba9f99a2de3afece04a57cb298955fe"
MODEL = "text-embedding-3-small"


class Cached:
    model = MODEL

    def __init__(self, vectors):
        self.vectors = vectors

    def embed(self, texts):
        return np.stack([self.vectors[_key(self.model, q)] for q in texts])


def frozen():
    require(sha(REL / "manifest.json") ==
            "81d16b9859fe22725fac3a245e7456ed503a1b1d924de8701613e8b7c7dc0826", "Manifest drift")
    manifest = read(REL / "manifest.json")
    for name, meta in manifest["files"].items():
        require(sha(REL / name) == meta["sha256"], name)
    tools = Toolset(Release(REL.name, REL, manifest, read(REL / "lineage.json")), Cached({}))
    with duckdb.connect(str(REL / "analysis.duckdb"), read_only=True) as conn:
        rows = golden.resolve(conn, tools.claims, tools.chapters)
    require(len({r.item.id for r in rows}) == len(rows) == 150 and
            Counter(r.item.category for r in rows) == golden.COUNTS and
            golden.golden_digest(rows) == DIGEST and
            json.loads(golden.as_json(rows)) == read(ROOT / "build/p02/p03/questions.json"),
            "Question set drift")
    return tools, rows


def evidence(tools, rows):
    results = {}
    for r in rows:
        item = r.item
        refs = []
        for h in r.hypotheses:
            claim = tools.tool_get_claim(h)["results"][0]
            require(claim["status"] == "final" and claim["verdict"] == r.verdicts.get(h, claim["verdict"]), h)
            refs.append(claim["source_id"])
        for key in r.untested:
            if key.startswith("ch"):
                require(not tools.tool_get_chapter(int(key[2:]))["results"][0]["tested"], key)
                refs.append("chapter:" + key[2:])
            else:
                c = tools.tool_get_claim(key)["results"][0]
                require(c["status"] == "untested" and not c["verdict"], key)
                refs.append(c["source_id"])
        if item.chapter is not None:
            chapter = tools.tool_get_chapter(item.chapter)["results"][0]
            refs.append(chapter["source_id"])
            refs.extend(tools.chapters[item.chapter]["note_ids"])
        for n in r.numbers:
            if "sql" in n:
                require(math.isfinite(n["value"]), item.id)
                refs.extend("table:" + t for t in tables(n["sql"]))
            else:
                refs.append("recipe:" + n["recipe"])
        if item.category == "adversarial":
            require(item.decline or item.must_not or r.untested or r.numbers, item.id)
            refs.append("policy/checks")
        require(refs, item.id)
        results[item.id] = dict(r.to_dict(), references=sorted(set(refs)))
    return results


def tables(sql):
    names = re.findall(r"\b(?:from|join)\s+(\w+)", sql, re.I)
    require(names, sql)
    return names


class TracedPanels(recipes.Panels):
    def _read(self, name, dtype):
        self.used.add(name)
        return super()._read(name, dtype)


def reruns(tools, rows):
    panels = TracedPanels(REL / "panels")
    mapping = read(REL / "lineage.json")["recipes"]
    result = {}
    for row in rows:
        for e in row.item.runs:
            panels.used = set()
            params, answer = recipes.run(panels, e.recipe, json.loads(e.params))
            value = float(answer.values[e.key])
            require(math.isfinite(value) and panels.used == set(mapping[e.recipe])
                    and recipes.RECIPES[e.recipe].hypothesis in row.hypotheses, row.item.id)
            result[row.item.id] = dict(recipe=e.recipe, panels=mapping[e.recipe], params=params,
                                       key=e.key, value=value, decimals=e.decimals)
    require(len(result) == 10 and {x["recipe"] for x in result.values()} ==
            set(recipes.RECIPES) == set(mapping), "Incomplete recipes")
    return result



def metrics(groups):
    """Each group contains the rank of the first hit for each required target."""
    if not groups:
        return {"queries": 0}
    return dict(queries=len(groups), targets=sum(map(len, groups)),
                complete_at_5=sum(max(g) <= 5 for g in groups),
                any_at_5=sum(min(g) <= 5 for g in groups),
                mrr=sum(1 / min(g) for g in groups) / len(groups),
                **{f"recall@{k}": sum(sum(r <= k for r in g) / len(g) for g in groups)
                   / len(groups) for k in (1, 3, 5)})


def targets(r):
    if r.item.chapter is not None:
        return "notes", [("chapter", r.item.chapter)]
    if r.item.numbers:
        return "catalog", [("table", t) for t in sorted({t for n in r.item.numbers
                                                        for t in tables(n.sql) if t != "summary_values"})]
    if r.item.category in ("method", "verdict", "cross"):
        return "analysis", [("hypothesis", h) for h in r.hypotheses]
    return None, []


def keyword(tools, rows):
    result, groups = {}, {}
    for r in rows:
        name, goals = targets(r)
        if not goals:
            result[r.item.id] = dict(status="structured or policy only")
            continue
        idx = tools.indexes[name]
        # BM25 ignores vector scores. Equal dense scores give stable document-ID tie breaks.
        hits = idx.search(r.item.question, np.zeros(idx.vectors.shape[1]), k=len(idx.ids), mode="bm25")
        ranks, missing = {}, []
        for field, target in goals:
            def match(doc, meta, text):
                if field == "table":
                    return doc == "table:" + target
                if meta.get(field) != target:
                    return False
                return r.item.category != "method" or all(
                    re.search(p, golden.normalise(text), re.I) for p in r.item.mentions)
            if not any(match(*entry) for entry in zip(idx.ids, idx.metas, idx.texts)):
                missing.append(str(target))
                continue
            ranks[str(target)] = next((i for i, hit in enumerate(hits, 1)
                                       if match(hit.doc_id, hit.meta, hit.text)), None)
        if not missing:
            group = [v or math.inf for v in ranks.values()]
            groups.setdefault(r.item.category, []).append(group)
        result[r.item.id] = dict(index=name, status="unavailable" if missing else "ranked",
                                 missing=missing, ranks=ranks, top5=[h.doc_id for h in hits[:5]])
    return dict(counts=Counter(x["status"] for x in result.values()),
                overall=metrics(sum(groups.values(), [])),
                categories={name: metrics(g) for name, g in groups.items()}, items=result)


def smoke(tools, rows):
    vectors = {}
    for base in (TRIAL, ROOT / "build"):
        with duckdb.connect(str(base / "cache/embeddings.duckdb"), read_only=True) as conn:
            for key, data in conn.execute("SELECT key, vector FROM vectors WHERE model=?", [MODEL]).fetchall():
                vec = np.array(data, dtype=np.float32)
                require(vec.shape == (1536,) and np.isclose(np.linalg.norm(vec), 1), "Invalid cache")
                vectors.setdefault(key, vec)
    stats = {}
    for name, idx in tools.indexes.items():
        require(idx.model == MODEL and idx.vectors.shape == (len(idx.ids), 1536)
                and np.allclose(np.linalg.norm(idx.vectors, axis=1), 1), name)
        stats[name] = len(idx.ids)
    cases = [c for c in retrieval_smoke.CASES if _key(MODEL, c.query) in vectors]
    require(cases, "No cached smoke cases")
    report = retrieval_smoke.run(REL / "indexes.duckdb", Cached(vectors), cases=cases)
    return dict(indexes=stats, golden_cached=[r.item.id for r in rows if _key(MODEL, r.item.question) in vectors],
                smoke_total=len(retrieval_smoke.CASES), measured=len(cases), hits=report["totals"],
                cases=[dict(case=asdict(c), ranks=ranks) for c, ranks in report["per_case"]])


if __name__ == "__main__":
    step, output = sys.argv[1:]
    value = {"evidence": evidence, "recipes": reruns, "keyword": keyword, "smoke": smoke}[step](*frozen())
    with Path(output).open("x", encoding="utf8") as stream:
        json.dump(dict(step=step, release=REL.name, digest=DIGEST, result=value),
                  stream, allow_nan=False, indent=2)
    print(step, "complete")
