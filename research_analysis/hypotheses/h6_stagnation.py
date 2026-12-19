"""H6 stagnation. Inputs are supplied by the caller."""
import json
import numpy as np
import pandas as pd
from ..results import Results


def annual(s):
    a = s.groupby(s.index.year).mean()
    n = s.groupby(s.index.year).size()
    full = n >= n.max() if len(n) else n
    return a[full | (n.index < n.index.max())]           # drop a partial final year

PERIODS = [(1948, 1973), (1973, 1995), (1995, 2004), (2004, 2014), (2014, None)]
def growth_table(a, periods=PERIODS):
    rows = []
    last, first = int(a.index.max()), int(a.index.min())
    for a0, a1 in periods:
        a1 = last if a1 is None else min(a1, last)
        if a0 < first < a1 - 10: a0 = first          # series starts later (Penn World Table: 1954)
        if a0 in a.index and a1 in a.index and a1 > a0:
            rows.append({"period": f"{a0}-{a1}", "start": a0, "end": a1,
                         "growth_pct_per_year": 100 * ((a[a1] / a[a0]) ** (1 / (a1 - a0)) - 1)})
    return pd.DataFrame(rows)

def productivity(economic_series):
    result = Results()
    lp = annual(economic_series("OPHNFB"))
    tfp = economic_series("RTFPNAUSA632NRUG"); tfp = tfp.groupby(tfp.index.year).mean()
    g_lp = growth_table(lp).assign(measure="Labour productivity (nonfarm business)")
    g_tfp = growth_table(tfp).assign(measure="Total factor productivity (Penn World Table)")
    ex = lp.drop(index=[y for y in (2020, 2021) if y in lp.index])
    post = int(lp.index.max())
    yr = lp.pct_change().loc[2015:post]
    yr_ex = yr.drop(index=[y for y in (2020, 2021) if y in yr.index])
    g_lp_ex = pd.DataFrame([{"period": f"2014-{post} excl. growth in 2020 and 2021", "start": 2014, "end": post,
                             "growth_pct_per_year": 100 * (np.prod(1 + yr_ex) ** (1 / len(yr_ex)) - 1),
                             "measure": "Labour productivity (nonfarm business)"}])
    result.log(f"2014-{post}, pandemic years' growth removed: {g_lp_ex.growth_pct_per_year.iloc[0]:.2f}% a year "
          f"(2020: {100 * yr.get(2020, np.nan):+.1f}%, 2021: {100 * yr.get(2021, np.nan):+.1f}%)")
    recent = growth_table(lp, [(2019, None), (2022, None)]).assign(measure="Labour productivity (nonfarm business)")
    prod = pd.concat([g_lp, g_tfp], ignore_index=True)
    result.table(prod, "h6a_productivity_growth", index=False)
    result.table(recent, "h6a_recent_productivity", index=False)
    result.log(f"Labour productivity data {lp.index.min()}-{lp.index.max()}; TFP {tfp.index.min()}-{tfp.index.max()}")
    result.log("Recent windows:"); result.log(recent.round(2).to_string(index=False))
    result.show(prod.pivot(index="period", columns="measure", values="growth_pct_per_year").round(2))
    return result, g_lp, g_lp_ex, g_tfp, prod, recent


def prices(economic_series):
    result = Results()
    ITEMS = {  # FRED id: (label, group)
        "CUUR0000SEEE01": ("Computers and peripherals", "bits"),
        "CUUR0000SEEE02": ("Computer software and accessories", "bits"),
        "CUUR0000SERA01": ("Televisions", "bits"),
        "CUUR0000SEED03": ("Wireless phone services", "bits"),
        "CUUR0000SEEB01": ("College tuition and fees", "atoms"),
        "CPIMEDSL":       ("Medical care", "atoms"),
        "CUUR0000SEHA":   ("Rent of primary residence", "atoms"),
        "CUUR0000SETG01": ("Airline fares", "atoms"),
        "CUUR0000SEHF01": ("Electricity", "atoms"),
        "CUUR0000SETA01": ("New vehicles", "atoms"),
        "CUUR0000SAF11":  ("Food at home", "atoms"),
    }
    cpi = annual(economic_series("CPIAUCNS"))
    END = int(cpi.index.max())
    rel, missing = {}, []
    for sid, (lab, grp) in ITEMS.items():
        s = economic_series(sid)
        if s.empty: missing.append(sid); continue
        a = annual(s)
        rel[sid] = (a / cpi.reindex(a.index)).dropna()
    if missing: result.log("FRED did not return:", missing)
    def ann_change(r, a0, a1):
        if a0 in r.index and a1 in r.index: return 100 * ((r[a1] / r[a0]) ** (1 / (a1 - a0)) - 1)
        return np.nan
    rows = []
    for sid, r in rel.items():
        lab, grp = ITEMS[sid]
        rows.append({"item": lab, "group": grp, "first_year": int(r.index.min()),
                     "real_change_2000_2014_pct_yr": ann_change(r, 2000, 2014),
                     f"real_change_2014_{END}_pct_yr": ann_change(r, 2014, END),
                     f"cumulative_2014_{END}_pct": 100 * (r[END] / r[2014] - 1) if 2014 in r.index and END in r.index else np.nan})
    bva = pd.DataFrame(rows).sort_values(["group", f"real_change_2014_{END}_pct_yr"])
    result.table(bva, "h6b_bits_vs_atoms", index=False)
    grp_avg = bva.groupby("group")[["real_change_2000_2014_pct_yr", f"real_change_2014_{END}_pct_yr"]].mean()
    result.log(grp_avg.round(2).to_string())
    result.show(bva.round(2))
    return result, END, ITEMS, bva, grp_avg, missing, rel


def investment(economic_series):
    result = Results()
    inv = {"Structures": "B009RC1Q027SBEA", "Equipment": "Y033RC1Q027SBEA", "Intellectual property products": "Y001RC1Q027SBEA"}
    tot = annual(economic_series("PNFI"))
    shares = pd.DataFrame({k: annual(economic_series(v)) for k, v in inv.items()}).div(tot, axis=0).dropna() * 100
    result.table(shares, "h6c_investment_shares")
    pick = [y for y in (1950, 1970, 1990, 2000, 2014, int(shares.index.max())) if y in shares.index]
    result.log(shares.loc[pick].round(1).to_string())
    return result, pick, shares


def longevity(economic_series):
    result = Results()
    le = economic_series("SPDYNLE00INUSA"); le = le.groupby(le.index.year).mean()
    LAST = int(le.index.max())
    spans = [(1960, 1970), (1970, 1980), (1980, 1990), (1990, 2000), (2000, 2010), (2010, 2019),   # 2019: last pre-pandemic year
             (2014, 2019), (2019, 2021), (2021, LAST), (2014, LAST)]
    dec = []
    for a0, a1 in spans:
        if a0 in le.index and a1 in le.index and a1 > a0:
            dec.append({"period": f"{a0}-{a1}", "years_gained": le[a1] - le[a0], "per_decade": (le[a1] - le[a0]) * 10 / (a1 - a0)})
    dec = pd.DataFrame(dec); result.table(dec, "h6d_life_expectancy", index=False)
    return result, dec, le


def summarize(bva, dec, g_lp_ex, grp_avg, le, missing, pick, prod, recent, shares):
    result = Results()
    rec = lambda df: json.loads(df.round(3).to_json(orient="records"))
    summary = {
        "productivity": rec(prod), "productivity_recent": rec(recent), "productivity_post2014_ex_covid": rec(g_lp_ex),
        "bits_vs_atoms": rec(bva), "group_avg": json.loads(grp_avg.round(3).to_json(orient="index")), "missing": missing,
        "investment_shares": json.loads(shares.loc[pick].round(2).to_json(orient="index")),
        "life_expectancy": rec(dec), "le_latest": [int(le.index.max()), round(float(le.iloc[-1]), 2)],
        "le_2014_2019": [round(float(le.get(2014, np.nan)), 2), round(float(le.get(2019, np.nan)), 2)],
    }

    result.log(json.dumps(summary, indent=1, default=str)[:5000])
    return result, summary
