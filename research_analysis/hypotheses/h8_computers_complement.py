"""H8 computers complement. Inputs are supplied by the caller."""
import json
import numpy as np
import pandas as pd
from ..results import Results
from .. import statistics, transforms


def annual(s):
    # Annual average over complete years only
    s = s.dropna()
    c = s.groupby(s.index.year).count()
    return s.groupby(s.index.year).mean()[c == c.max()]

def aggregate(labor_series):
    result = Results()
    prod, earn, share = annual(labor_series("OPHNFB")), annual(labor_series("LES1252881600Q")), annual(labor_series("PRS85006173"))
    epop, unemp = annual(labor_series("LNS12300060")), annual(labor_series("UNRATE"))
    LAST = int(min(prod.index.max(), earn.index.max(), epop.index.max()))
    periods = [(1979, 1995), (1995, 2004), (2004, 2014), (2014, LAST)]
    gr = lambda s, a, b: 100 * np.log(s.loc[b] / s.loc[a]) / (b - a)
    agg = pd.DataFrame({f"{a}-{b}": {
        "Labour productivity, % per year": gr(prod, a, b),
        "Real median weekly earnings, % per year": gr(earn, a, b),
        "Labour share, change in points": share.loc[b] - share.loc[a] if a in share.index and b in share.index else np.nan,
        "Prime-age employment rate at end, %": epop.loc[b]} for a, b in periods}).round(2)
    result.table(agg, "h8a_aggregate_periods")
    levels = pd.DataFrame({"prime_age_employment_rate": epop, "unemployment_rate": unemp}).loc[[2000, 2007, 2014, 2019, LAST]].round(1)
    result.log(levels.to_string()); result.show(agg)
    return result, LAST, agg, earn, epop, levels, prod, unemp


def occupations(END, ai, labor_series, o14, o22, oE, onet, xw):
    result = Results()
    result.log(f"OEWS detailed occupations: 2014 {len(o14)}, 2022 {len(o22)}, {END} {len(oE)}; crosswalk rows {len(xw)}")
    g10, g18 = transforms.soc_groups(o14.occ_code, pd.concat([o22.occ_code, oE.occ_code]), xw)


    def to_groups(o, gmap, yr):
        o = o.assign(g=o.occ_code.map(gmap)).dropna(subset=["g", "emp"])
        o = o.assign(wx=o.wage * o.emp, ew=o.emp.where(o.wage.notna()))
        a = o.groupby("g").agg(emp=("emp", "sum"), wx=("wx", "sum"), ew=("ew", "sum"))
        a["wage"] = (a.wx / a.ew).where(a.ew > 0)
        return a[["emp", "wage"]].add_suffix(f"_{yr}")


    def score(codes, weights, table):
        # Employment-weighted mean of a code-level score table; OEWS aggregates (codes ending in 0) use their detailed codes
        rows = []
        for c, w in zip(codes, weights):
            if c in table.index:
                v = table.loc[[c]].mean()
            elif c.endswith("0"):
                v = table[table.index.str[:6] == c[:6]].mean()
            else:
                continue
            rows.append(v.rename(c).to_frame().T.assign(_w=w if w > 0 else 1.0))
        return pd.concat(rows) if rows else pd.DataFrame()


    sE = score(oE.occ_code, oE.emp.fillna(0), onet).assign(g=lambda d: d.index.map(g18))
    wmean = lambda d, cols: pd.Series({c: np.average(d[c].dropna(), weights=d._w[d[c].notna()]) if d[c].notna().any() else np.nan for c in cols})
    onet_g = sE.groupby("g").apply(lambda d: wmean(d, ["computer", "automation", "repetitive"]))

    P = to_groups(o14, g10, 2014).join(to_groups(o22, g18, 2022), how="outer").join(to_groups(oE, g18, END), how="outer").join(onet_g)
    first = oE.assign(g=oE.occ_code.map(g18)).sort_values("emp", ascending=False).groupby("g")
    P["title"] = first.title.first(); P["n_codes"] = first.occ_code.nunique()
    P.loc[P.n_codes > 1, "title"] = P.title + " (and related)"

    if len(ai):
        sA = score(o14.occ_code, o14.emp.fillna(0), ai.to_frame("aioe")).assign(g=lambda d: d.index.map(g10))
        P = P.join(sA.groupby("g").apply(lambda d: wmean(d, ["aioe"])))

    cpi = annual(labor_series("CPIAUCSL"))
    defl = lambda y: cpi.loc[y] if y in cpi.index else cpi.iloc[-1]
    both = P[(P.emp_2014 > 0) & (P[f"emp_{END}"] > 0)].copy()
    cov = {"share_2014_emp_matched": round(100 * both.emp_2014.sum() / P.emp_2014.sum(), 1),
           f"share_{END}_emp_matched": round(100 * both[f"emp_{END}"].sum() / P[f"emp_{END}"].sum(), 1),
           "groups": int(len(both)), "groups_with_onet": int(both.computer.notna().sum())}
    result.log("Coverage:", cov)

    yrs = END - 2014
    both["g_emp"] = 100 * np.log(both[f"emp_{END}"] / both.emp_2014) / yrs
    both["g_wage"] = 100 * (np.log(both[f"wage_{END}"] / both.wage_2014) - np.log(defl(END) / defl(2014))) / yrs


    def wz(x, w):
        m = np.average(x[x.notna()], weights=w[x.notna()]); s = np.sqrt(np.average((x[x.notna()] - m) ** 2, weights=w[x.notna()]))
        return (x - m) / s


    for v in ["computer", "automation", "repetitive"] + (["aioe"] if "aioe" in both else []):
        both[f"z_{v}"] = wz(both[v], both.emp_2014)
    both["z_logwage"] = wz(np.log(both.wage_2014), both.emp_2014)          # starting pay level (computer-heavy jobs pay more)
    result.show(both[["title", "emp_2014", f"emp_{END}", "wage_2014", f"wage_{END}", "computer", "automation", "repetitive", "g_emp", "g_wage"]].describe().round(2))
    return result, END, P, both, cov, defl, wz, yrs


def quintiles(END, both, defl):
    result = Results()
    def wquint(x, w, q=5):
        # Quintiles holding equal shares of base-year employment
        o = x.sort_values().index; cw = w.loc[o].cumsum() / w.loc[o].sum()
        return pd.Series(np.minimum((cw * q).apply(np.ceil).astype(int), q), index=o).reindex(x.index)


    def quint_table(result, d, var, base, end, label):
        d = d.dropna(subset=[var]).copy(); d["q"] = wquint(d[var], d[f"emp_{base}"])
        n = end - base
        t = d.groupby("q").apply(lambda g: pd.Series({
            f"mean_{var}": np.average(g[var], weights=g[f"emp_{base}"]), "occupations": len(g),
            f"emp_{base}_m": g[f"emp_{base}"].sum() / 1e6, f"emp_{end}_m": g[f"emp_{end}"].sum() / 1e6,
            "emp_growth_pct_yr": 100 * np.log(g[f"emp_{end}"].sum() / g[f"emp_{base}"].sum()) / n,
            "real_wage_growth_pct_yr": 100 * (np.log((g[f"wage_{end}"] * g[f"emp_{end}"]).sum() / g[f"emp_{end}"].sum()
                                               / ((g[f"wage_{base}"] * g[f"emp_{base}"]).sum() / g[f"emp_{base}"].sum()))
                                          - np.log(defl(end) / defl(base))) / n}))
        t.index = [f"Q{i} ({'least' if i == 1 else 'most' if i == 5 else ''})".replace(" ()", "") for i in t.index]
        result.table(t.round(3), label)
        return t


    ok = both.dropna(subset=["wage_2014", f"wage_{END}"])
    q_comp = quint_table(result, ok, "computer", 2014, END, "h8b_quintiles_computer")
    q_auto = quint_table(result, ok, "automation", 2014, END, "h8b_quintiles_automation")
    q_rep = quint_table(result, ok, "repetitive", 2014, END, "h8b_quintiles_repetitive")
    q_pay = quint_table(result, ok.assign(pay_2014_k=ok.wage_2014 / 1000), "pay_2014_k", 2014, END, "h8b_quintiles_pay")
    result.log(f"Correlation of computer use with 2014 log pay: {np.corrcoef(ok.dropna(subset=['computer']).computer, np.log(ok.dropna(subset=['computer']).wage_2014))[0, 1]:.2f}")
    result.log("By importance of computers:"); result.show(q_comp.round(2))
    result.log("By degree of automation:"); result.show(q_auto.round(2))
    result.log("By repetitiveness:"); result.show(q_rep.round(2))
    result.log("By 2014 pay ($ thousands):"); result.show(q_pay.round(2))
    return result, ok, q_auto, q_comp, q_pay, q_rep, quint_table


def regressions(ok):
    result = Results()
    reg = ok.dropna(subset=["z_computer", "z_automation", "z_repetitive", "z_logwage"])
    R = []
    for y in ["g_emp", "g_wage"]:
        for spec in (["z_computer"], ["z_computer", "z_automation", "z_repetitive"], ["z_computer", "z_automation", "z_repetitive", "z_logwage"]):
            r = statistics.wls(reg[y], reg[spec].values, reg.emp_2014, spec).assign(y=y, spec=" + ".join(spec))
            R.append(r[r.x != "const"])
    R = pd.concat(R, ignore_index=True)
    result.table(R, "h8b_regressions", index=False)
    result.show(R.round(3))
    return result, R, reg


def movers(END, ok):
    result = Results()
    big = ok[ok.emp_2014 >= 100_000].sort_values("g_emp")
    cols = ["title", "emp_2014", f"emp_{END}", "g_emp", "g_wage", "computer", "automation", "repetitive"]
    movers = pd.concat([big.head(12).assign(list="fastest decline"), big.tail(12).iloc[::-1].assign(list="fastest growth")])[cols + ["list"]]
    result.table(movers.round(2), "h8b_movers", index=False)
    result.log(f"Occupations with 100,000+ workers in 2014: {len(big)}")
    result.show(movers.round(2))
    return result, movers


def exposure(END, both, defl, quint_table, wz):
    result = Results()
    q_pre = q_post = None
    AI = {}
    if "z_aioe" in both:
        a = both.dropna(subset=["z_aioe", "wage_2014", "wage_2022", f"wage_{END}"]).copy()
        a = a[a.emp_2022 > 0]
        for base, end, tag in [(2014, 2022, "pre"), (2022, END, "post")]:
            n = end - base
            a[f"g_emp_{tag}"] = 100 * np.log(a[f"emp_{end}"] / a[f"emp_{base}"]) / n
            a[f"g_wage_{tag}"] = 100 * (np.log(a[f"wage_{end}"] / a[f"wage_{base}"]) - np.log(defl(end) / defl(base))) / n
        q_pre = quint_table(result, a, "aioe", 2014, 2022, "h8c_quintiles_aioe_2014_2022")
        q_post = quint_table(result, a.assign(emp_2014=a.emp_2022), "aioe", 2022, END, f"h8c_quintiles_aioe_2022_{END}")
        RA = []
        for tag in ["pre", "post"]:
            for y in ["g_emp", "g_wage"]:
                a["z_lw"] = wz(np.log(a[f"wage_{2014 if tag == 'pre' else 2022}"]), a.emp_2014 if tag == "pre" else a.emp_2022)
                for spec in (["z_aioe"], ["z_aioe", "z_computer"], ["z_aioe", "z_computer", "z_lw"]):
                    d_ = a.dropna(subset=spec)
                    r = statistics.wls(d_[f"{y}_{tag}"], d_[spec].values, d_.emp_2014 if tag == "pre" else d_.emp_2022, spec)
                    RA.append(r[r.x != "const"].assign(y=y, period=tag, spec=" + ".join(spec)))
        RA = pd.concat(RA, ignore_index=True); result.table(RA, "h8c_regressions", index=False)
        top_ai = a[a.emp_2022 >= 100_000].nlargest(12, "aioe")[["title", "aioe", "emp_2014", "emp_2022", f"emp_{END}", "g_emp_pre", "g_emp_post", "g_wage_pre", "g_wage_post"]]
        result.table(top_ai.round(2), "h8c_most_exposed", index=False)
        AI = {"n": int(len(a)), "quintiles_pre": json.loads(q_pre.round(3).to_json(orient="index")),
              "quintiles_post": json.loads(q_post.round(3).to_json(orient="index")),
              "regressions": json.loads(RA.round(4).to_json(orient="records")),
              "most_exposed": json.loads(top_ai.round(2).to_json(orient="records"))}
        result.log("2014-2022:"); result.show(q_pre.round(2)); result.log(f"2022-{END}:"); result.show(q_post.round(2)); result.show(RA.round(3)); result.show(top_ai.round(2))
    else:
        result.log("AI exposure scores not available; H8c skipped.")
    return result, AI, q_post, q_pre


def summarize(AI, END, LAST, R, agg, cov, levels, movers, ok, q_auto, q_comp, q_pay, q_rep, reg, yrs):
    result = Results()
    rec = lambda df: json.loads(df.round(4).to_json(orient="records"))
    summary = {
        "end_year": END, "last_aggregate_year": LAST,
        "aggregate_periods": json.loads(agg.to_json(orient="columns")),
        "employment_levels": json.loads(levels.to_json(orient="index")),
        "coverage": cov,
        "quintiles_computer": json.loads(q_comp.round(3).to_json(orient="index")),
        "quintiles_automation": json.loads(q_auto.round(3).to_json(orient="index")),
        "quintiles_repetitive": json.loads(q_rep.round(3).to_json(orient="index")),
        "quintiles_pay": json.loads(q_pay.round(3).to_json(orient="index")),
        "corr_computer_logpay": round(float(np.corrcoef(reg.computer, np.log(reg.wage_2014))[0, 1]), 3),
        "regressions": rec(R),
        "movers": json.loads(movers.round(2).to_json(orient="records")),
        "aggregate_emp_growth_pct_yr": round(100 * np.log(ok[f"emp_{END}"].sum() / ok.emp_2014.sum()) / yrs, 3),
        "ai": AI,
    }

    result.log(json.dumps(summary, indent=1, default=str)[:6000])
    return result, summary
