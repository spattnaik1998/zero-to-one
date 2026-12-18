"""Re-analysis recipes: named, parameterised re-runs of the H1, H2, H3 and H7 analyses (spec 6.3).

Recipes, not code: the model chooses a recipe and its parameters, never the computation. Each
recipe repeats its notebook's steps on the released panels (output/panels/, written by panels.py
with thiel_common's own builders), so its default parameters reproduce the notebook's published
numbers. `REPRODUCES` lists those numbers and tests/test_analysis.py checks every one of them
against output/hN_summary.json at its published precision.

A recipe is a pure function of the panels and its parameters: no randomness, no clock, no files
written. It returns a `Result`: headline values (names carry their unit suffix, as in the results
tables), at most one table, an optional chart specification, and notes on method. It runs inside
the sandbox (rag/analysis/sandbox.py), never in the serving process.
"""
from __future__ import annotations

import gzip
import io
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

YEARS = (2011, 2025)                 # the panels' span
BOOK_YEAR = 2014
MAX_TABLE_ROWS = 40
MIN_FIRMS = 20                       # a regression needs at least this many firms (clusters)
MIN_OBS = 50


class RecipeError(ValueError):
    """Bad parameters or too little data. The message goes back to the model, so it says what to change."""


# ---------------------------------------------------------------- parameters
@dataclass(frozen=True)
class Param:
    kind: str                         # int | number | choice | sic_codes
    doc: str
    default: object = None
    lo: float | None = None
    hi: float | None = None
    choices: tuple = ()


SIC = re.compile(r"\d{2,4}")


def check_params(recipe: "Recipe", given: dict) -> dict:
    """The recipe's parameters with defaults filled in. Raises RecipeError naming what is wrong."""
    unknown = sorted(k for k, v in given.items() if v is not None and k not in recipe.params)
    if unknown:
        raise RecipeError(f"{recipe.name} does not take {unknown}; its parameters are {sorted(recipe.params)}")
    out = {}
    for name, p in recipe.params.items():
        v = given.get(name)
        if v is None:
            out[name] = list(p.default) if isinstance(p.default, (list, tuple)) else p.default
            continue
        if p.kind in ("int", "number"):
            if isinstance(v, bool) or not isinstance(v, (int, float)) or (p.kind == "int" and not float(v).is_integer()):
                raise RecipeError(f"{name} must be {'an integer' if p.kind == 'int' else 'a number'}")
            if not math.isfinite(v) or (p.lo is not None and v < p.lo) or (p.hi is not None and v > p.hi):
                raise RecipeError(f"{name} must be between {p.lo:g} and {p.hi:g}")
            out[name] = int(v) if p.kind == "int" else float(v)
        elif p.kind == "choice":
            if v not in p.choices:
                raise RecipeError(f"{name} must be one of {list(p.choices)}")
            out[name] = v
        elif p.kind == "sic_codes":
            if not isinstance(v, list) or not 1 <= len(v) <= 20 or \
                    not all(isinstance(x, str) and SIC.fullmatch(x) for x in v):
                raise RecipeError(f"{name} must be a list of 1-20 SIC code prefixes, each 2-4 digits as text "
                                  "(e.g. ['737'] for software, ['4512'] for scheduled airlines)")
            out[name] = sorted(set(v))
        else:
            raise AssertionError(p.kind)
    return out


# ---------------------------------------------------------------- data
class Panels:
    """The released panels, read once each. `directory` holds <name>.csv.gz."""

    def __init__(self, directory: Path):
        self.directory = Path(directory)
        self._cache: dict[str, pd.DataFrame] = {}

    def _read(self, name: str, dtype: dict) -> pd.DataFrame:
        if name not in self._cache:
            data = (self.directory / f"{name}.csv.gz").read_bytes()
            with gzip.open(io.BytesIO(data), "rt", encoding="utf-8") as f:
                self._cache[name] = pd.read_csv(f, dtype=dtype, keep_default_na=False, na_values=[""])
        return self._cache[name].copy()

    def floats(self) -> pd.DataFrame:
        return self._read("float_panel", {"cik": "int64", "entityName": str, "year": "int64", "end": str,
                                          "val": "float64"})

    def financials(self) -> pd.DataFrame:
        return self._read("financials", {"cik": "int64", "entityName": str, "year": "int64", "revenue": "float64",
                                         "op_income": "float64", "net_income": "float64", "assets": "float64"})

    def sic(self) -> pd.Series:
        d = self._read("sic_codes", {"cik": "int64", "sic": str})
        return d.set_index("cik").sic

    def expense_tags(self) -> pd.DataFrame:
        return self._read("expense_tags", {"cik": "int64", "year": "int64", "sm": "float64", "rd": "float64"})


# ---------------------------------------------------------------- results
@dataclass
class Result:
    values: dict                      # headline numbers; names carry unit suffixes (_pct, _bn, _tn)
    table: dict | None = None         # {"title", "columns", "rows"}, at most MAX_TABLE_ROWS rows
    chart: dict | None = None         # see rag/analysis/charts.py
    notes: list = field(default_factory=list)
    sample: dict = field(default_factory=dict)


def _num(v):
    """A plain JSON number: numpy scalars unwrapped, NaN and infinities as None."""
    if v is None or isinstance(v, (bool, np.bool_)):
        return None if v is None else bool(v)
    if isinstance(v, (np.integer, int)):
        return int(v)
    v = float(v)
    return v if math.isfinite(v) else None


def _table(title: str, df: pd.DataFrame, note: str | None = None) -> dict:
    rows = [[_num(x) if not isinstance(x, str) else x for x in r] for r in df.itertuples(index=False)]
    shown = rows[:MAX_TABLE_ROWS]
    return {"title": title, "columns": [str(c) for c in df.columns], "rows": shown,
            "truncated": len(rows) > len(shown), **({"note": note} if note else {})}


def _sic_match(sic: pd.Series, codes) -> pd.Series:
    if not codes:
        return pd.Series(True, index=sic.index)
    s = sic.fillna("").astype(str)
    return s.str.startswith(tuple(codes))


def _years(params, lo_key="first_year", hi_key="last_year"):
    a, b = params[lo_key], params[hi_key]
    if a > b:
        raise RecipeError(f"{lo_key} ({a}) must not be after {hi_key} ({b})")
    return a, b


def _regression(df, y, xs, fes, cluster="cik") -> pd.DataFrame:
    import thiel_common as tc
    d = df.dropna(subset=[y, *xs])
    firms, obs = d[cluster].nunique(), len(d)
    if firms < MIN_FIRMS or obs < MIN_OBS:
        raise RecipeError(f"too little data for a regression: {obs} firm-years from {firms} firms "
                          f"(need at least {MIN_OBS} and {MIN_FIRMS}); widen the industries or years")
    for x in xs:
        if d[x].nunique() < 2:
            raise RecipeError(f"{x} does not vary in this sample, so its effect cannot be estimated")
    return tc.fe_ols(d, y, xs, fes, cluster)


def _coef(t: pd.DataFrame, x: str, prefix: str = "") -> dict:
    r = t.loc[x]
    return {f"{prefix}coef": _num(r["coef"]), f"{prefix}se": _num(r["se"]), f"{prefix}p": _num(r["p"])}


# ---------------------------------------------------------------- H1
def h1_end_year(panel: pd.DataFrame) -> int:
    """The notebook's end year: the last with at least 90% of the prior three years' median count of
    filers (late filers leave the newest year incomplete)."""
    counts = panel.groupby("year").size()
    ok = [y for y in counts.index if y < 2013 or counts[y] >= 0.9 * counts.loc[y - 3:y - 1].median()]
    return int(max(ok))


def h1_wealth_creation(p: Panels, base_year: int, end_year: int | None, min_base_value_m: float) -> Result:
    import thiel_common as tc
    panel = p.floats()
    end_max = h1_end_year(panel)
    end = end_max if end_year is None else end_year
    if end > end_max:
        raise RecipeError(f"end_year can be at most {end_max}: later years are incomplete because of late filers")
    if end <= base_year:
        raise RecipeError(f"end_year ({end}) must be after base_year ({base_year})")
    a_all = tc.value_near(panel, base_year, (0, -1, 1))
    b = tc.value_near(panel, end, (0, -1))
    a = a_all[a_all >= min_base_value_m * 1e6]
    if len(a) < MIN_FIRMS:
        raise RecipeError(f"only {len(a)} firms in the {base_year} cohort; lower min_base_value_m")
    names = panel.sort_values("year").groupby("cik").entityName.last()
    surv = a.index.intersection(b.index)
    d_surv = (b[surv] - a[surv]).sort_values(ascending=False)
    exits = a.index.difference(b.index)
    entrants = b.index.difference(a_all.index)

    def k_for_all(gains, total):
        c = np.cumsum(np.sort(gains)[::-1])
        tol = total * (1 - 1e-9)
        return int(np.argmax(c >= tol) + 1) if total > 0 and len(c) and c[-1] >= tol else None

    net_neutral = d_surv.sum()
    net_lower = d_surv.sum() - a[exits].sum()
    k_neutral, k_lower = k_for_all(d_surv.values, net_neutral), k_for_all(d_surv.values, net_lower)
    values = {
        "base_year": base_year, "end_year": end, "firms_in_cohort": len(a), "survivors": len(surv),
        "exits": len(exits), "entrants": len(entrants),
        "survivor_share_losing_pct": 100 * (d_surv < 0).mean() if len(d_surv) else None,
        "net_gain_neutral_tn": net_neutral / 1e12, "net_gain_lower_tn": net_lower / 1e12,
        "entrant_value_tn": b[entrants].sum() / 1e12,
        "k_all_gain_neutral": k_neutral, "k_all_gain_lower": k_lower,
        "k_pct_of_cohort_neutral": None if k_neutral is None else 100 * k_neutral / len(a),
        "k_pct_of_cohort_lower": None if k_lower is None else 100 * k_lower / len(a),
        "top10_share_of_net_neutral_pct": 100 * d_surv.head(10).sum() / net_neutral if net_neutral else None,
    }
    top = pd.DataFrame({"firm": names.reindex(d_surv.index[:10]).fillna("").values,
                        "gain_bn": d_surv.values[:10] / 1e9,
                        "cum_share_of_net_pct": 100 * d_surv.cumsum().values[:10] / net_neutral if net_neutral else np.nan})
    notes = [f"Firms filing public float in {base_year} (or the year either side) are tracked to {end}.",
             "Survivors contribute their change in float. Exits are counted two ways: worth their base-year "
             "value (neutral) or worth nothing (lower bound).",
             "k is the number of top gainers whose gains alone add up to the cohort's whole net gain."]
    if min_base_value_m:
        notes.append(f"Only firms with at least ${min_base_value_m:,.0f} million of float in {base_year} are in the cohort.")
    chart = None
    if net_neutral > 0 and len(d_surv):
        cum = 100 * d_surv.cumsum().values / net_neutral
        idx = _log_sample(len(cum))
        series = [{"label": "Exits worth their base-year value", "x": [int(i + 1) for i in idx], "y": [_num(cum[i]) for i in idx]}]
        if net_lower > 0:
            low = 100 * d_surv.cumsum().values / net_lower
            series.append({"label": "Exits worth nothing", "x": [int(i + 1) for i in idx], "y": [_num(low[i]) for i in idx],
                           "dashed": True})
        chart = {"title": f"Cumulative share of net gain, firms public in {base_year}, to {end}",
                 "xlabel": "Firms ranked by dollar gain (log)", "ylabel": "% of cohort's net gain", "xlog": True,
                 "hline": 100, "series": series}
    return Result(values, _table(f"Largest gains, {base_year} to {end}", top), chart, notes)


def _log_sample(n: int, points: int = 300) -> list[int]:
    if n <= points:
        return list(range(n))
    return sorted(set(np.unique(np.round(np.logspace(0, math.log10(n), points)).astype(int) - 1).tolist()) | {n - 1})


def h1_tail(p: Panels, top_n: int, first_year: int, last_year: int | None, split_year: int) -> Result:
    import thiel_common as tc
    panel = p.floats()
    end_max = h1_end_year(panel)
    last = end_max if last_year is None else last_year
    if last > end_max:
        raise RecipeError(f"last_year can be at most {end_max}: later years are incomplete because of late filers")
    if not first_year <= split_year < last:
        raise RecipeError(f"split_year must be from first_year ({first_year}) up to the year before last_year ({last})")
    rows = []
    for y, g in panel.groupby("year"):
        if not first_year <= y <= last:
            continue
        v = g.val.values
        if len(v) < top_n:
            raise RecipeError(f"{y} has only {len(v)} filers; lower top_n")
        f = tc.tail_fit(v, xmin=np.sort(v)[-top_n])
        rows.append({"year": int(y), "n_firms": len(v), "alpha": f["alpha"], "alpha_se": f["se"],
                     "top10_share_pct": 100 * tc.top_share(v, k=10), "top1pct_share_pct": 100 * tc.top_share(v, frac=0.01)})
    dist = pd.DataFrame(rows).set_index("year")
    pre, post = dist.loc[first_year:split_year], dist.loc[split_year + 1:last]
    values = {"top_n": top_n, "first_year": first_year, "last_year": last, "split_year": split_year,
              "alpha_mean_before": pre.alpha.mean(), "alpha_mean_after": post.alpha.mean(),
              "alpha_first_year": dist.alpha.iloc[0], "alpha_last_year": dist.alpha.iloc[-1],
              "top10_share_first_year_pct": dist.top10_share_pct.iloc[0],
              "top10_share_last_year_pct": dist.top10_share_pct.iloc[-1]}
    notes = [f"The power-law exponent alpha is fitted each year to the {top_n} largest filers by public float "
             "(maximum likelihood, Clauset-Shalizi-Newman), so the tail measured is comparable over time.",
             "A lower alpha means a heavier tail: more of the value sits with the largest firms.",
             f"'Before' averages {first_year}-{split_year}; 'after' averages {split_year + 1}-{last}."]
    chart = {"title": f"Tail exponent, top {top_n} firms by public float", "xlabel": "Year", "ylabel": "alpha",
             "vline": BOOK_YEAR + 0.7,
             "series": [{"label": f"alpha, top {top_n}", "x": list(dist.index), "y": [_num(x) for x in dist.alpha],
                         "band": [[_num(a - 1.96 * s) for a, s in zip(dist.alpha, dist.alpha_se)],
                                  [_num(a + 1.96 * s) for a, s in zip(dist.alpha, dist.alpha_se)]]}]}
    return Result(values, _table("Tail exponent and concentration by year", dist.reset_index()), chart, notes)


# ---------------------------------------------------------------- H2
def _h2_firms(p: Panels) -> pd.DataFrame:
    """The H2 notebook's firm-year panel (Part B), before any industry or year filter."""
    fin = p.financials()
    fin["sic"] = fin.cik.map(p.sic())
    fin = fin.dropna(subset=["sic", "revenue"])
    s2 = fin.sic.str[:2].astype(int)
    fin = fin[~s2.between(60, 67) & (s2 < 90) & (fin.revenue >= 1e7)].copy()
    bad = (fin.revenue >= 1e12) | ((fin.revenue > 1e9) & (fin.revenue > 20 * fin.assets))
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
    return fin


H2_SPECS = {
    "share": (["share"], ["ind_year"]),
    "leader": (["leader"], ["ind_year"]),
    "dominant": (["dominant"], ["ind_year"]),
    "share_pre_post": (["share", "share_x_post"], ["ind_year"]),
    "share_and_size": (["share", "log_rev"], ["sector_year"]),
}
H2_MEANING = {
    "share": "market share (revenue / industry revenue, 0-1), comparing firms in the same industry and year",
    "leader": "being the largest firm in the industry (1 or 0), comparing firms in the same industry and year",
    "dominant": "holding at least half the industry's revenue (1 or 0), comparing firms in the same industry and year",
    "share_pre_post": "market share, plus its extra effect from 2015 on (share x post-2014)",
    "share_and_size": "market share holding firm size (log revenue) fixed, comparing firms in the same 2-digit "
                      "sector and year",
}


def h2_share_margin(p: Panels, measure: str, outcome: str, sic_codes, first_year: int, last_year: int) -> Result:
    a, b = _years({"first_year": first_year, "last_year": last_year})
    fin = _h2_firms(p)
    # industry shares are computed over all filers first; filtering whole industries or years afterwards
    # leaves every firm's share unchanged
    fin = fin[_sic_match(fin.sic, sic_codes) & fin.year.between(a, b)].copy()
    xs, fes = H2_SPECS[measure]
    if measure == "share_pre_post" and not (a <= 2014 < b):
        raise RecipeError("share_pre_post compares 2011-2014 with 2015 on: the years must include both")
    t = _regression(fin, outcome, xs, fes)
    main = xs[0]
    values = {"measure": measure, "outcome": outcome, **_coef(t, main),
              "firm_years": int(t.loc[main, "n"]), "firms": int(t.loc[main, "clusters"]),
              "industries": int(fin.dropna(subset=[outcome]).sic.nunique()),
              f"mean_{outcome}_pct": 100 * fin[outcome].mean()}
    if measure == "share_pre_post":
        values.update(_coef(t, "share_x_post", "post2014_extra_"))
    if measure == "share_and_size":
        values.update(_coef(t, "log_rev", "size_"))
    bins = [0, .01, .02, .05, .1, .2, .35, .5, .75, 1.0001]
    labels = ["<1%", "1-2%", "2-5%", "5-10%", "10-20%", "20-35%", "35-50%", "50-75%", ">75%"]
    fin["dm"] = fin[outcome] - fin.groupby("ind_year")[outcome].transform("mean")
    fin["share_band"] = pd.cut(fin.share, bins, labels=labels, right=False)
    grp = fin.dropna(subset=["dm"]).groupby("share_band", observed=True)
    tab = pd.DataFrame({"firm_years": grp.size(), f"median_{outcome}_vs_industry_pct": grp.dm.median() * 100}).reset_index()
    tab["share_band"] = tab.share_band.astype(str)
    series = []
    for lab, g in (("2011-2014", fin[fin.year <= 2014]), ("2015 on", fin[fin.year >= 2015])):
        s = g.dropna(subset=["dm"]).groupby("share_band", observed=True).dm.median() * 100
        if len(s):
            series.append({"label": lab, "x": [str(x) for x in s.index], "y": [_num(v) for v in s.values]})
    what = "operating margin" if outcome == "op_margin" else "return on assets"
    notes = [f"Regression of {what} on {H2_MEANING[measure]}; standard errors clustered by firm.",
             "Firms are SEC filers outside finance (SIC 60-67) and public administration, with revenue of "
             "$10 million or more; market share is within the 4-digit SIC industry, in industries with at "
             "least 3 filers.",
             f"Years {a}-{b}" + (f"; industries with SIC codes starting {', '.join(sic_codes)}." if sic_codes else
                                 "; all industries.")]
    chart = {"title": f"{what.capitalize()} by market-share band (median, vs industry-year mean)",
             "xlabel": "Revenue share of the firm's 4-digit SIC industry",
             "ylabel": f"{what}, points vs industry mean", "hline": 0, "categorical": True,
             "series": series} if series else None
    return Result(values, _table("By market-share band", tab), chart, notes)


def h2_industry_margin(p: Panels, sic_codes, first_year: int, last_year: int) -> Result:
    if not sic_codes:
        raise RecipeError("h2_industry_margin needs sic_codes: the industry to measure, e.g. ['4512'] for airlines")
    a, b = _years({"first_year": first_year, "last_year": last_year})
    fin = p.financials()
    fin["sic"] = fin.cik.map(p.sic())
    d = fin[_sic_match(fin.sic, sic_codes) & fin.sic.notna() & fin.year.between(a, b)]
    if d.empty:
        raise RecipeError(f"no SEC filers with SIC codes starting {', '.join(sic_codes)} in {a}-{b}")
    g = d.groupby("year")
    tab = pd.DataFrame({"firms": g.size(), "revenue_bn": g.revenue.sum() / 1e9,
                        "op_income_bn": g.op_income.sum() / 1e9,
                        "op_margin_pct": g.op_income.sum() / g.revenue.sum() * 100}).reset_index()
    pre, post = tab[tab.year <= 2014], tab[tab.year >= 2015]
    values = {"first_year": int(tab.year.min()), "last_year": int(tab.year.max()),
              "firms_last_year": int(tab.firms.iloc[-1]), "op_margin_last_year_pct": tab.op_margin_pct.iloc[-1],
              "op_margin_mean_2011_2014_pct": pre.op_margin_pct.mean() if len(pre) else None,
              "op_margin_mean_2015_on_pct": post.op_margin_pct.mean() if len(post) else None}
    notes = [f"Every SEC filer whose SIC code starts {', '.join(sic_codes)}, as in the H2 notebook's airline "
             "comparison (SIC 4512).",
             "Aggregate operating margin: the sum of operating income divided by the sum of revenue, each year. "
             "Averages of yearly margins are simple means over years."]
    chart = {"title": f"Aggregate operating margin, SIC {', '.join(sic_codes)}", "xlabel": "Year",
             "ylabel": "Operating margin, %", "hline": 0, "vline": BOOK_YEAR + 0.7,
             "series": [{"label": "Operating margin", "x": tab.year.tolist(), "y": [_num(x) for x in tab.op_margin_pct]}]}
    return Result(values, _table("By year", tab), chart, notes)


# ---------------------------------------------------------------- H3
def _h3_firms(p: Panels) -> pd.DataFrame:
    import thiel_common as tc
    fin = tc.financial_panel(range(YEARS[0], YEARS[1] + 1), sic=p.sic(), raw=p.financials())
    return fin[fin.assets >= 1e7].copy()


def h3_decile_persistence(p: Panels, years_later: int, first_year: int, last_year: int, sic_codes) -> Result:
    import thiel_common as tc
    a, b = _years({"first_year": first_year, "last_year": last_year})
    k = years_later
    fin = _h3_firms(p)
    fin["roa_dev"] = fin.roa - fin.groupby("year").roa.transform("median")
    fin["roa_dec"] = fin.groupby("year").roa.transform(lambda s: pd.qcut(s.rank(method="first"), 10, labels=False))
    roa = fin.pivot_table(index="cik", columns="year", values="roa_dev")
    dec = fin.pivot_table(index="cik", columns="year", values="roa_dec")
    in_sector = set(fin.loc[_sic_match(fin.sic, sic_codes), "cik"])
    bases = [t for t in sorted(fin.year.unique()) if a <= t <= b and t + k in dec.columns]
    if not bases:
        raise RecipeError(f"no base year from {a} to {b} has data {k} years later (the panel ends in "
                          f"{int(fin.year.max())})")
    rows = []
    for t in bases:
        top = dec.index[(dec[t] == 9) & dec.index.isin(in_sector)]
        if not len(top):
            continue
        nxt = dec.loc[top, t + k]
        rows.append({"base_year": int(t), "firms": len(top), "still_top_decile_pct": 100 * (nxt == 9).mean(),
                     "below_median_pct": 100 * (nxt <= 4).mean(), "no_longer_in_data_pct": 100 * nxt.isna().mean()})
    if not rows:
        raise RecipeError("no top-decile firms in these industries and years")
    pers = pd.DataFrame(rows)
    d = pd.concat([pd.DataFrame({"x": roa[t], "y": roa[t + k], "cik": roa.index}) for t in bases])
    d = d[d.cik.isin(in_sector)].dropna()
    d = d[d.x.between(d.x.quantile(0.01), d.x.quantile(0.99))]
    if d.cik.nunique() < MIN_FIRMS:
        raise RecipeError("too few firms to estimate how much of a profitability gap survives; widen the sample")
    r = tc.fe_ols(d, "y", ["x"], [], "cik")
    values = {"years_later": k, "base_years": f"{bases[0]}-{bases[-1]}",
              "still_top_decile_pct": pers.still_top_decile_pct.mean(), "below_median_pct": pers.below_median_pct.mean(),
              "no_longer_in_data_pct": pers.no_longer_in_data_pct.mean(),
              "gap_persistence_slope": _num(r.loc["x", "coef"]), "gap_persistence_se": _num(r.loc["x", "se"]),
              "top_decile_firms_per_base_year": pers.firms.mean()}
    notes = [f"Firms in the top decile of return on assets (ROA) in a base year, and where they are {k} "
             f"year{'s' if k != 1 else ''} later; shares are averaged over base years {bases[0]}-{bases[-1]}.",
             "Deciles are ranked among all non-financial SEC filers with assets of $10 million or more. "
             "'No longer in the data' means the firm no longer files (acquired, merged, delisted or failed) "
             "or reports no ROA.",
             "The persistence slope regresses ROA's gap from the yearly median k years later on the gap in the "
             "base year (1 = the gap lasts in full, 0 = it disappears); the top and bottom 1% are trimmed and "
             "standard errors are clustered by firm."]
    if sic_codes:
        notes.append(f"Only firms with SIC codes starting {', '.join(sic_codes)} are followed; deciles are still "
                     "ranked among all firms.")
    chart = {"title": f"Top-decile ROA firms, {k} years later, by base year", "xlabel": "Base year",
             "ylabel": "% of top-decile firms",
             "series": [{"label": lab, "x": pers.base_year.tolist(), "y": [_num(v) for v in pers[col]]}
                        for lab, col in (("Still top decile", "still_top_decile_pct"),
                                         ("Below the median", "below_median_pct"),
                                         ("No longer in the data", "no_longer_in_data_pct"))]}
    return Result(values, _table("By base year", pers), chart, notes)


def h3_top_survival(p: Panels, top_n: int, years_later: int, base_year: int) -> Result:
    pf = p.floats()
    names = pf.sort_values("year").groupby("cik").entityName.last()
    rank = pf.assign(r=pf.groupby("year").val.rank(ascending=False, method="first")).pivot_table(
        index="cik", columns="year", values="r")
    end = int(pf.year.max())
    if base_year >= end:
        raise RecipeError(f"base_year must be before {end}")
    surv = []
    for t in range(YEARS[0], end - years_later + 1):
        x, y = rank.index[rank[t] <= top_n], rank.index[rank[t + years_later] <= top_n]
        surv.append({"base_year": t, "still_top_pct": 100 * len(x.intersection(y)) / top_n})
    surv = pd.DataFrame(surv)
    if surv.empty:
        raise RecipeError(f"the panel ends in {end}, so no base year has data {years_later} years later")
    cohort = rank.index[rank[base_year] <= top_n]
    cohort_tab = pd.DataFrame({"firm": names.reindex(cohort).fillna("").values,
                               f"rank_{base_year}": rank.loc[cohort, base_year].values,
                               f"rank_{end}": rank.loc[cohort, end].values}).sort_values(f"rank_{base_year}")
    still = int((cohort_tab[f"rank_{end}"] <= top_n).sum())
    values = {"top_n": top_n, "years_later": years_later, "mean_still_top_pct": surv.still_top_pct.mean(),
              "first_base_year": int(surv.base_year.min()), "last_base_year": int(surv.base_year.max()),
              "cohort_year": base_year, "end_year": end, "cohort_still_top_at_end": still}
    notes = [f"Firms are ranked by public float each year (successor-linked, so Google and Alphabet are one firm). "
             f"Survival is the share of a year's top {top_n} still in the top {top_n} {years_later} years later.",
             f"The cohort table follows the top {top_n} of {base_year} to {end}; a missing rank means the firm "
             f"no longer files."]
    chart = {"title": f"Share of the top {top_n} still in the top {top_n} {years_later} years later",
             "xlabel": "Base year", "ylabel": "%",
             "series": [{"label": f"Top {top_n}", "x": surv.base_year.tolist(), "y": [_num(v) for v in surv.still_top_pct]}]}
    return Result(values, _table(f"Top {top_n} of {base_year}, ranks in {end}", cohort_tab), chart, notes,
                  {"survival_by_base_year": surv.to_dict("records")})


# ---------------------------------------------------------------- H7
def _h7_firms(p: Panels) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The H7 notebook's panel `d` and its firm-years reporting both S&M and R&D (`both`)."""
    import thiel_common as tc
    fin = tc.financial_panel(range(YEARS[0], YEARS[1] + 1), sic=p.sic(), raw=p.financials())
    d = fin.merge(p.expense_tags(), on=["cik", "year"], how="left")
    d["sm_int"] = d.sm / d.revenue
    d["rd_int"] = d.rd / d.revenue
    both = d[(d.sm > 0) & (d.rd > 0) & d.sm_int.between(0, 3) & d.rd_int.between(0, 3)].copy()
    return d, both


def h7_intensity(p: Panels, sic_codes, first_year: int, last_year: int, min_revenue_bn: float) -> Result:
    a, b = _years({"first_year": first_year, "last_year": last_year})
    _, both = _h7_firms(p)
    sub = both[_sic_match(both.sic, sic_codes)]
    if min_revenue_bn:
        big = sub.groupby("cik").revenue.max() >= min_revenue_bn * 1e9     # in any year
        sub = sub[sub.cik.isin(big[big].index)]
    sub = sub[sub.year.between(a, b)]
    if sub.cik.nunique() < 3:
        raise RecipeError(f"only {sub.cik.nunique()} firms report both sales-and-marketing and R&D spending in "
                          "this sample; widen it")
    by_year = sub.groupby("year").agg(firm_years=("cik", "size"), median_sm_pct=("sm_int", lambda x: 100 * x.median()),
                                      median_rd_pct=("rd_int", lambda x: 100 * x.median()),
                                      sm_above_rd_pct=("sm", lambda x: 100 * (x > sub.loc[x.index, "rd"]).mean()))
    by_year = by_year.reset_index()
    values = {"median_sm_pct": 100 * sub.sm_int.median(), "median_rd_pct": 100 * sub.rd_int.median(),
              "sm_above_rd_pct": 100 * (sub.sm > sub.rd).mean(), "firm_years": len(sub), "firms": sub.cik.nunique(),
              "first_year": int(sub.year.min()), "last_year": int(sub.year.max())}
    notes = ["Sales-and-marketing (S&M) and R&D spending as a share of revenue, for SEC filers that report both "
             "(about one in five filers does), outside finance, with revenue of $10 million or more.",
             "Medians over firm-years; 'S&M above R&D' is the share of firm-years spending more on sales and "
             "marketing than on R&D.",
             ("Industries with SIC codes starting " + ", ".join(sic_codes) + "." if sic_codes else "All industries.")
             + (f" Only firms with revenue of ${min_revenue_bn:g} billion or more in at least one year."
                if min_revenue_bn else "")]
    chart = {"title": "Median spending as a share of revenue", "xlabel": "Year", "ylabel": "% of revenue",
             "vline": BOOK_YEAR + 0.7,
             "series": [{"label": "Sales and marketing", "x": by_year.year.tolist(), "y": [_num(v) for v in by_year.median_sm_pct]},
                        {"label": "R&D", "x": by_year.year.tolist(), "y": [_num(v) for v in by_year.median_rd_pct]}]}
    return Result(values, _table("By year", by_year), chart, notes)


def h7_growth(p: Panels, sic_codes, first_year: int, last_year: int) -> Result:
    a, b = _years({"first_year": first_year, "last_year": last_year})
    d, both = _h7_firms(p)
    both = both.sort_values(["cik", "year"])
    nxt = d.set_index(["cik", "year"]).revenue.to_dict()
    both["rev_next"] = [nxt.get((c, y + 1), np.nan) for c, y in zip(both.cik, both.year)]
    both["g_next"] = np.log(both.rev_next / both.revenue)
    both["log_rev"] = np.log(both.revenue)
    both["ind_year"] = both.sic + "_" + both.year.astype(str)
    g = both[both.g_next.between(-2, 2) & both.sm_int.between(0, 2) & both.rd_int.between(0, 2)]
    g = g[_sic_match(g.sic, sic_codes) & g.year.between(a, b)]
    t = _regression(g, "g_next", ["sm_int", "rd_int", "log_rev"], ["ind_year"])
    values = {**_coef(t, "sm_int", "sm_"), **_coef(t, "rd_int", "rd_"), "firm_years": int(t.loc["sm_int", "n"]),
              "firms": int(t.loc["sm_int", "clusters"])}
    tab = pd.DataFrame([{"variable": x, "coef": t.loc[x, "coef"], "se": t.loc[x, "se"], "p": t.loc[x, "p"]}
                        for x in ("sm_int", "rd_int", "log_rev")])
    notes = ["Regression of next year's revenue growth, log(revenue at t+1 / revenue at t), on this year's "
             "sales-and-marketing and R&D spending as shares of revenue, holding firm size (log revenue) fixed "
             "and comparing firms in the same 4-digit SIC industry and year; standard errors clustered by firm.",
             "A coefficient of 0.1 means 10 points more spending (as a share of revenue) goes with about 1 log "
             "point (about 1%) more growth the next year. Base years " + f"{a}-{b}"
             + ("; industries with SIC codes starting " + ", ".join(sic_codes) + "." if sic_codes else "; all industries.")]
    return Result(values, _table("Coefficients", tab), None, notes)


# ---------------------------------------------------------------- the registry
@dataclass(frozen=True)
class Recipe:
    name: str
    hypothesis: str
    title: str
    description: str
    params: dict
    fn: object


_FIRST = Param("int", "First year (2011-2025).", YEARS[0], *YEARS)
_LAST = Param("int", "Last year (2011-2025).", YEARS[1], *YEARS)
_SICS = Param("sic_codes", "SIC code prefixes to keep, e.g. ['737'] software, ['4512'] airlines, ['28'] chemicals "
                           "and pharma. Omit for all industries.")

RECIPES = {r.name: r for r in (
    Recipe("h1_wealth_creation", "H1", "How few firms created the wealth",
           "Tracks every firm public in a base year to an end year and counts how many top gainers account for "
           "the cohort's whole net gain in public float (H1b), optionally only firms above a size.",
           {"base_year": Param("int", "Cohort year (default 2014).", 2014, 2011, 2024),
            "end_year": Param("int", "End year (default: the last complete year).", None, 2012, 2025),
            "min_base_value_m": Param("number", "Only firms with at least this much public float in the base year, "
                                                "in $ millions (default 0).", 0.0, 0, 1e6)},
           h1_wealth_creation),
    Recipe("h1_tail", "H1", "Power-law tail of firm size",
           "Fits the power-law exponent of public float to the largest N firms each year, and compares the "
           "average before and after a split year (H1a).",
           {"top_n": Param("int", "Number of largest firms the tail is fitted to (default 500).", 500, 50, 2000),
            "first_year": _FIRST, "last_year": Param("int", "Last year (default: the last complete year).", None, *YEARS),
            "split_year": Param("int", "Last year of the 'before' period (default 2014).", BOOK_YEAR, *YEARS)},
           h1_tail),
    Recipe("h2_share_margin", "H2", "Market share and margins",
           "Regresses operating margin or return on assets on market share, industry leadership or dominance "
           "among public firms in the same industry and year (H2b), for any industries and years.",
           {"measure": Param("choice", "What explains margins: share (market share, the default), leader (the "
                                       "industry's largest firm), dominant (half the industry's revenue or more), "
                                       "share_pre_post (share, and its change from 2015 on) or share_and_size "
                                       "(share, holding firm size fixed).", "share", choices=tuple(H2_SPECS)),
            "outcome": Param("choice", "op_margin (operating margin, default) or roa (return on assets).", "op_margin",
                             choices=("op_margin", "roa")),
            "sic_codes": _SICS, "first_year": _FIRST, "last_year": _LAST},
           h2_share_margin),
    Recipe("h2_industry_margin", "H2", "An industry's aggregate operating margin",
           "Aggregate operating margin by year for any industry, as the H2 notebook does for airlines (H2c).",
           {"sic_codes": Param("sic_codes", "SIC code prefixes of the industry, e.g. ['4512'] scheduled airlines "
                                            "(required)."),
            "first_year": _FIRST, "last_year": _LAST},
           h2_industry_margin),
    Recipe("h3_decile_persistence", "H3", "Does high profitability last",
           "Follows firms in the top decile of return on assets for k years and estimates how much of a "
           "profitability gap survives (H3a), for any base years and industries.",
           {"years_later": Param("int", "Years later (1-10, default 5).", 5, 1, 10),
            "first_year": Param("int", "First base year (default 2011).", YEARS[0], *YEARS),
            "last_year": Param("int", "Last base year (default 2014).", BOOK_YEAR, *YEARS),
            "sic_codes": _SICS},
           h3_decile_persistence),
    Recipe("h3_top_survival", "H3", "Do the largest firms stay on top",
           "Share of the N largest firms by public float still in the top N k years later, and what became of "
           "one year's top N (H3c).",
           {"top_n": Param("int", "Size of the top group (5-100, default 20).", 20, 5, 100),
            "years_later": Param("int", "Years later (1-10, default 5).", 5, 1, 10),
            "base_year": Param("int", "Year of the cohort followed to the end (default 2014).", BOOK_YEAR, 2011, 2024)},
           h3_top_survival),
    Recipe("h7_intensity", "H7", "Sales and marketing against R&D",
           "Median sales-and-marketing and R&D spending as shares of revenue, and how often S&M exceeds R&D, "
           "for any industries, years and firm size (H7a).",
           {"sic_codes": Param("sic_codes", "SIC code prefixes (default ['737'], software and internet).", ["737"]),
            "first_year": _FIRST, "last_year": _LAST,
            "min_revenue_bn": Param("number", "Only firms with at least this revenue in some year, $ billions "
                                              "(default 0).", 0.0, 0, 1000)},
           h7_intensity),
    Recipe("h7_growth", "H7", "Does distribution spending buy growth",
           "Regresses next year's revenue growth on sales-and-marketing and R&D intensity, within industry and "
           "year (H7b), for any industries and years.",
           {"sic_codes": _SICS, "first_year": _FIRST, "last_year": _LAST},
           h7_growth),
)}


def run(panels: Panels, name: str, params: dict) -> tuple[dict, Result]:
    """Validate and run one recipe. Returns the parameters used (defaults filled in) and the result."""
    if name not in RECIPES:
        raise RecipeError(f"unknown recipe {name!r}; recipes are {sorted(RECIPES)}")
    recipe = RECIPES[name]
    used = check_params(recipe, params)
    return used, recipe.fn(panels, **used)


# ---------------------------------------------------------------- published numbers each recipe reproduces
# (recipe, params, value name or ("table"/"sample", ...) path, summary file, summary path, scale, decimals)
# `scale` converts the recipe's value to the summary's (a fraction published as 0.123 is 12.3 here, so 0.01).
REPRODUCES = [
    ("h1_wealth_creation", {}, "k_all_gain_neutral", "h1", "wealth_creation.k_all_gain_neutral", 1, 3),
    ("h1_wealth_creation", {}, "k_all_gain_lower", "h1", "wealth_creation.k_all_gain_lower", 1, 3),
    ("h1_wealth_creation", {}, "firms_in_cohort", "h1", "wealth_creation.firms_2014", 1, 3),
    ("h1_wealth_creation", {}, "survivors", "h1", "wealth_creation.survivors", 1, 3),
    ("h1_wealth_creation", {}, "exits", "h1", "wealth_creation.exits", 1, 3),
    ("h1_wealth_creation", {}, "entrants", "h1", "wealth_creation.entrants", 1, 3),
    ("h1_wealth_creation", {}, "net_gain_neutral_tn", "h1", "wealth_creation.net_gain_neutral_tn", 1, 3),
    ("h1_wealth_creation", {}, "net_gain_lower_tn", "h1", "wealth_creation.net_gain_lower_tn", 1, 3),
    ("h1_wealth_creation", {}, "survivor_share_losing_pct", "h1", "wealth_creation.survivor_share_losing_pct", 1, 3),
    ("h1_wealth_creation", {}, "top10_share_of_net_neutral_pct", "h1", "wealth_creation.top10_share_of_net_neutral_pct", 1, 3),
    ("h1_tail", {}, "alpha_mean_before", "h1", "alpha_top500_2011_14", 1, 3),
    ("h1_tail", {}, "alpha_mean_after", "h1", "alpha_top500_post", 1, 3),
    ("h1_tail", {"first_year": 2014}, "alpha_first_year", "h1", "alpha_top500_base_end[0]", 1, 3),
    ("h1_tail", {}, "alpha_last_year", "h1", "alpha_top500_base_end[1]", 1, 3),
    ("h1_tail", {}, "top10_share_last_year_pct", "h1", "top10_share_base_end[1]", 0.01, 4),
    ("h2_share_margin", {}, "coef", "h2", "opm_share.coef", 1, 4),
    ("h2_share_margin", {}, "se", "h2", "opm_share.se", 1, 4),
    ("h2_share_margin", {}, "firm_years", "h2", "n_firm_years", 1, 0),
    ("h2_share_margin", {}, "firms", "h2", "n_firms", 1, 0),
    ("h2_share_margin", {"measure": "leader"}, "coef", "h2", "opm_leader.coef", 1, 4),
    ("h2_share_margin", {"measure": "dominant"}, "coef", "h2", "opm_dominant.coef", 1, 4),
    ("h2_share_margin", {"measure": "share_pre_post"}, "coef", "h2", "opm_share_pre.coef", 1, 4),
    ("h2_share_margin", {"measure": "share_pre_post"}, "post2014_extra_coef", "h2", "opm_share_post_interaction.coef", 1, 4),
    ("h2_share_margin", {"measure": "share_and_size"}, "coef", "h2", "opm_share_given_size_sector.coef", 1, 4),
    ("h2_share_margin", {"measure": "share_and_size"}, "size_coef", "h2", "opm_size_given_share_sector.coef", 1, 4),
    ("h2_share_margin", {"outcome": "roa"}, "coef", "h2", "roa_share.coef", 1, 4),
    ("h2_share_margin", {"outcome": "roa", "measure": "leader"}, "coef", "h2", "roa_leader.coef", 1, 4),
    ("h2_share_margin", {"outcome": "roa", "measure": "share_and_size"}, "coef", "h2", "roa_share_given_size_sector.coef", 1, 4),
    *[("h2_industry_margin", {"sic_codes": ["4512"]}, ("table", "year", y, "op_margin_pct"), "h2",
       f"airlines_vs_bigtech_margin.{y}.airlines_op_margin_pct", 1, 1) for y in range(2011, 2026)],
    *[("h3_decile_persistence", {"years_later": k}, col, "h3", f"top_decile.base 2011-2014|k={k}.{key}", 0.01, 3)
      for k in (1, 3, 5, 10) for col, key in (("still_top_decile_pct", "still_top_decile"),
                                              ("below_median_pct", "below_median"), ("no_longer_in_data_pct", "gone"))],
    *[("h3_decile_persistence", {"years_later": k, "first_year": 2015, "last_year": 2025}, col, "h3",
       f"top_decile.base 2015+|k={k}.{key}", 0.01, 3)
      for k in (1, 3, 5) for col, key in (("still_top_decile_pct", "still_top_decile"), ("no_longer_in_data_pct", "gone"))],
    *[("h3_decile_persistence", {"years_later": k}, "gap_persistence_slope", "h3",
       f"reversion_slopes.base 2011-2014|k={k}[0]", 1, 3) for k in (1, 3, 5, 10)],
    *[("h3_decile_persistence", {"years_later": k, "first_year": 2015, "last_year": 2025}, "gap_persistence_slope",
       "h3", f"reversion_slopes.base 2015+|k={k}[0]", 1, 3) for k in (1, 3, 5)],
    ("h3_top_survival", {}, "cohort_still_top_at_end", "h3", "top20_2014_still", 1, 0),
    *[("h3_top_survival", {}, ("sample", "survival_by_base_year", i, "still_top_pct"), "h3",
       f"top_survival[{i}].top20_survive", 0.01, 2) for i in range(10)],
    *[("h3_top_survival", {"top_n": 10}, ("sample", "survival_by_base_year", i, "still_top_pct"), "h3",
       f"top_survival[{i}].top10_survive", 0.01, 2) for i in range(10)],
    ("h7_intensity", {}, "median_sm_pct", "h7", "by_sector.Software and internet.median_sm_pct", 1, 2),
    ("h7_intensity", {}, "median_rd_pct", "h7", "by_sector.Software and internet.median_rd_pct", 1, 2),
    ("h7_intensity", {}, "sm_above_rd_pct", "h7", "by_sector.Software and internet.pct_firms_sm_above_rd", 1, 2),
    ("h7_intensity", {"min_revenue_bn": 1}, "median_sm_pct", "h7", "software_1bn.median_sm_pct", 1, 2),
    ("h7_intensity", {"min_revenue_bn": 1}, "median_rd_pct", "h7", "software_1bn.median_rd_pct", 1, 2),
    ("h7_intensity", {"min_revenue_bn": 1}, "sm_above_rd_pct", "h7", "software_1bn.pct_sm_above_rd", 1, 1),
    ("h7_intensity", {"min_revenue_bn": 1}, "firms", "h7", "software_1bn.firms", 1, 0),
    *[("h7_growth", params, f"{v}_coef", "h7", f"growth_regressions[{i}].coef", 1, 4)
      for i, params, v in ((0, {}, "sm"), (1, {}, "rd"), (2, {"sic_codes": ["737"]}, "sm"), (3, {"sic_codes": ["737"]}, "rd"),
                           (4, {"last_year": 2014}, "sm"), (5, {"last_year": 2014}, "rd"),
                           (6, {"first_year": 2015}, "sm"), (7, {"first_year": 2015}, "rd"))],
]
