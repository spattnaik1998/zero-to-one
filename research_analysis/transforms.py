"""Shared transforms for notebook and sandbox callers."""
import numpy as np
import pandas as pd

SUCCESSOR = {
    1288776: 1652044,   # Google Inc. -> Alphabet Inc. (2015 holding-company reorganisation)
    1441634: 1649338,   # Avago Technologies -> Broadcom Ltd (2016)
    1649338: 1730168,   # Broadcom Ltd -> Broadcom Inc. (2018 redomicile)
    64670: 1613103,     # Medtronic Inc. -> Medtronic plc (2015, Covidien deal)
    884905: 1707925,    # Praxair -> Linde plc (2018 merger with Linde AG)
    1001039: 1744489,   # Walt Disney Co -> new Walt Disney Co (2019, 21st Century Fox deal)
    701221: 1739940,    # Cigna Corp -> Cigna Group (2018, Express Scripts deal)
    29915: 1666700,     # Dow Chemical -> DowDuPont / DuPont de Nemours (2017 merger)
    30554: 1666700,     # E. I. du Pont -> DowDuPont / DuPont de Nemours (2017 merger)
    53669: 833444,      # Johnson Controls Inc. -> Johnson Controls International plc (2016, Tyco)
    1545158: 1637459,   # Kraft Foods Group -> Kraft Heinz (2015)
}




def _final(cik):
    seen = set()
    while cik in SUCCESSOR and cik not in seen:
        seen.add(cik); cik = SUCCESSOR[cik]
    return cik


def link_successors(df: pd.DataFrame) -> pd.DataFrame:
    """Re-key predecessor filers to their final successor. In a year where the successor itself
    reports, its value is used (it already includes the predecessor); otherwise predecessors'
    values are summed (two merging firms count as one combined position)."""
    df = df.copy()
    df["orig_cik"] = df["cik"]
    df["cik"] = df["cik"].map(_final)
    own = df[df.cik == df.orig_cik]
    pred = df[df.cik != df.orig_cik]
    pred = pred[~pred.set_index(["cik", "year"]).index.isin(own.set_index(["cik", "year"]).index)]
    pred = pred.groupby(["cik", "year"], as_index=False).agg(
        entityName=("entityName", "last"), end=("end", "last"), val=("val", "sum"))
    return pd.concat([own.drop(columns="orig_cik"), pred], ignore_index=True)


def value_near(panel: pd.DataFrame, year: int, window=(0, -1, 1)) -> pd.Series:
    """Each filer's value in `year`, or else in the nearest year listed in `window`
    (offsets tried in order). Covers firms whose filing landed outside one year's frames."""
    piv = panel.pivot_table(index="cik", columns="year", values="val", aggfunc="last")
    out = pd.Series(np.nan, index=piv.index)
    for off in window:
        if year + off in piv.columns:
            out = out.fillna(piv[year + off])
    return out.dropna()


def fix_scale_errors(df: pd.DataFrame, thr: float = 2.5, tol: float = 1.0):
    """Repair filings tagged at the wrong scale (typically 1,000x too large or too small).

    For each firm, the reference level is the median log10 value over its years. A value more
    than `thr` orders of magnitude (about 300x) away from that reference is divided or multiplied
    by 1,000; the fix is kept if the result lies within `tol` orders of magnitude of the
    reference, otherwise the observation is dropped. Medians are recomputed after a first pass
    so that firms with several bad years are judged against their good years."""
    df = df.copy()
    lv = np.log10(df.val)
    ref = lv.groupby(df.cik).transform("median")
    # second pass: reference from values that are not obviously off
    good = (lv - ref).abs() < thr
    ref2 = lv.where(good).groupby(df.cik).transform("median").fillna(ref)
    dev = lv - ref2
    action = pd.Series("ok", index=df.index)
    for sign, factor in ((1, 1e-3), (-1, 1e3)):
        cand = sign * dev > thr
        fixed = np.log10(df.val * factor)
        okfix = cand & ((fixed - ref2).abs() < tol)
        df.loc[okfix, "val"] = df.loc[okfix, "val"] * factor
        action[okfix] = "rescaled x1000" if factor > 1 else "rescaled /1000"
        action[cand & ~okfix] = "dropped"
    log = df.assign(action=action, deviation=dev.round(2))[action != "ok"][
        ["cik", "entityName", "year", "val", "deviation", "action"]]
    return df[action != "dropped"], log


def soc_groups(codes2010, codes2018, xwalk: pd.DataFrame) -> tuple[dict, dict]:
    """Assign SOC 2010 and SOC 2018 codes to stable groups: connected components of the crosswalk.
    Codes absent from the crosswalk that end in 0 (OEWS aggregates such as 29-1060) join every
    code sharing their first five digits. Returns two dicts code -> group id."""
    parent = {}

    def find(a):
        parent.setdefault(a, a)
        while parent[a] != a:
            parent[a] = parent[parent[a]]; a = parent[a]
        return a

    def union(a, b):
        parent[find(a)] = find(b)

    for a, b in zip(xwalk.soc2010, xwalk.soc2018):
        union("A" + a, "B" + b)
    side_codes = {"A": set(xwalk.soc2010), "B": set(xwalk.soc2018)}
    for side, codes in (("A", codes2010), ("B", codes2018)):
        for c in set(codes):
            if c in side_codes[side]:
                continue
            kids = [k for k in side_codes[side] if c.endswith("0") and k[:6] == c[:6]]
            for k in kids:
                union(side + c, side + k)
            if not kids:
                find(side + c)                       # stays on its own (matched only if the code is unchanged)
    # unchanged codes not in the crosswalk: link A:x with B:x
    for c in set(codes2010) & set(codes2018):
        if c not in side_codes["A"] and c not in side_codes["B"]:
            union("A" + c, "B" + c)
    g10 = {c: find("A" + c) for c in set(codes2010)}
    g18 = {c: find("B" + c) for c in set(codes2018)}
    return g10, g18


def clean_financials(raw, sic) -> pd.DataFrame:
    """Cleaned non-financial firm-year panel used from H2 on: numeric columns, SIC codes, revenue >= $10m,
    revenue scale errors dropped, operating margin within +/-100%, ROA within +/-100% (else NaN).
    Predecessor CIKs are re-keyed to their successors (Google -> Alphabet etc.).
    `raw`: annual_financials(years) already loaded (the re-analysis recipes pass the released panel)."""
    fin = numeric_financials(raw)
    fin["sic"] = fin.cik.map(sic)
    fin["cik"] = fin.cik.map(_final)
    fin["sic"] = fin.sic.fillna(fin.cik.map(sic))
    fin = fin.dropna(subset=["sic", "revenue"])
    fin = fin.sort_values("revenue").groupby(["cik", "year"], as_index=False).last()   # one row per firm-year
    s2 = fin.sic.str[:2].astype(int)
    fin = fin[~s2.between(60, 67) & (s2 < 90) & (fin.revenue >= 1e7)].copy()
    bad = (fin.revenue >= 1e12) | ((fin.revenue > 1e9) & (fin.revenue > 20 * fin.assets))
    fin = fin[~bad].copy()
    fin["op_margin"] = fin.op_income / fin.revenue
    fin["roa"] = (fin.net_income / fin.assets.where(fin.assets > 0)).replace([np.inf, -np.inf], np.nan)
    fin = fin[fin.op_margin.between(-1, 1)].copy()
    fin.loc[~fin.roa.between(-1, 1), "roa"] = np.nan
    return fin


def h1_end_year(panel: pd.DataFrame) -> int:
    """The notebook's end year: the last with at least 90% of the prior three years' median count of
    filers (late filers leave the newest year incomplete)."""
    counts = panel.groupby("year").size()
    ok = [y for y in counts.index if y < 2013 or counts[y] >= 0.9 * counts.loc[y - 3:y - 1].median()]
    return int(max(ok))


def competition_sample(raw, sic):
    """As-filed H2 universe. Preserve source order to break revenue ties."""
    fin = numeric_financials(raw)
    fin["sic"] = fin.cik.map(sic)
    fin = fin.dropna(subset=["sic", "revenue"])
    s2 = fin.sic.str[:2].astype(int)
    fin = fin[~s2.between(60, 67) & (s2 < 90) & (fin.revenue >= 1e7)].copy()
    bad = (fin.revenue >= 1e12) | ((fin.revenue > 1e9) & (fin.revenue > 20 * fin.assets))
    dropped = fin[bad].copy()
    fin = fin[~bad].copy()
    fin["op_margin"] = fin.op_income / fin.revenue
    fin["roa"] = (fin.net_income / fin.assets.where(fin.assets > 0)).replace([np.inf, -np.inf], np.nan)
    fin = fin[fin.op_margin.between(-1, 1)].copy()
    fin.loc[~fin.roa.between(-1, 1), "roa"] = np.nan
    fin["ind_year"] = fin.sic + "_" + fin.year.astype(str)
    fin["sector_year"] = fin.sic.str[:2] + "_" + fin.year.astype(str)
    tot = fin.groupby("ind_year").revenue.transform("sum")
    nfirm = fin.groupby("ind_year").revenue.transform("size")
    fin["share"] = fin.revenue / tot
    fin = fin[nfirm >= 3].copy()
    fin["rank"] = fin.groupby("ind_year").revenue.rank(ascending=False, method="first")
    fin["leader"] = (fin["rank"] == 1).astype(float)
    fin["dominant"] = (fin.share >= 0.5).astype(float)
    fin["log_rev"] = np.log(fin.revenue.to_numpy(dtype=float))
    fin["post"] = (fin.year >= 2015).astype(float)
    fin["share_x_post"] = fin.share * fin.post
    return fin, dropped


def expense_intensity(panel):
    """Require positive disclosures and cap both intensities at three."""
    d = panel.copy()
    d["sm_int"] = d.sm / d.revenue
    d["rd_int"] = d.rd / d.revenue
    both = d[(d.sm > 0) & (d.rd > 0) & d.sm_int.between(0, 3) & d.rd_int.between(0, 3)].copy()
    return d, both

def numeric_financials(raw):
    """Normalize as-filed amounts without changing row order."""
    fin = raw.copy()
    for col in ["revenue", "op_income", "net_income", "assets"]:
        fin[col] = pd.to_numeric(fin[col], errors="coerce").astype(float)
    fin["year"] = fin["year"].astype(int)
    return fin
