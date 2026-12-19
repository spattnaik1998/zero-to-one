"""H3 durability. Inputs are supplied by the caller."""
import json
import numpy as np
import pandas as pd
from ..results import Results
from .. import statistics, transforms


def firm_sample(fin):
    result = Results()
    fin = fin[fin.assets >= 1e7].copy()
    result.log(f"{len(fin):,} firm-years, {fin.cik.nunique():,} firms, {fin.year.min()}-{fin.year.max()}")
    return result, fin


def persistence(fin):
    fin = fin.copy()
    result = Results()
    fin["roa_dev"] = fin.roa - fin.groupby("year").roa.transform("median")
    fin["roa_dec"] = fin.groupby("year").roa.transform(lambda s: pd.qcut(s.rank(method="first"), 10, labels=False))
    roa = fin.pivot_table(index="cik", columns="year", values="roa_dev")
    dec = fin.pivot_table(index="cik", columns="year", values="roa_dec")
    years = sorted(fin.year.unique())

    rows = []
    for t in years:
        top = dec.index[dec[t] == 9]
        for k in range(1, 11):
            if t + k not in dec.columns: continue
            nxt = dec.loc[top, t + k]
            rows.append({"base": t, "k": k, "n": len(top), "still_top_decile": (nxt == 9).mean(),
                         "below_median": (nxt <= 4).mean(), "gone": nxt.isna().mean()})
    pers = pd.DataFrame(rows)
    pers["period"] = np.where(pers.base <= 2014, "base 2011-2014", "base 2015+")
    pers_k = pers.groupby(["period", "k"])[["still_top_decile", "below_median", "gone", "n"]].mean().round(3)
    result.table(pers, "h3a_top_decile_persistence", index=False)

    rev = []
    for k in range(1, 11):
        for per, bases in [("base 2011-2014", [t for t in years if t <= 2014]), ("base 2015+", [t for t in years if t >= 2015])]:
            d = pd.concat([pd.DataFrame({"x": roa[t], "y": roa.get(t + k), "cik": roa.index, "t": t}) for t in bases if t + k in roa.columns]
                          ) if any(t + k in roa.columns for t in bases) else pd.DataFrame()
            if d.empty: continue
            d = d.dropna()
            d = d[d.x.between(d.x.quantile(0.01), d.x.quantile(0.99))]
            r = statistics.fe_ols(d, "y", ["x"], [], "cik")
            rev.append({"period": per, "k": k, "slope": r.loc["x", "coef"], "se": r.loc["x", "se"], "n": int(r.loc["x", "n"])})
    rev = pd.DataFrame(rev); result.table(rev, "h3a_mean_reversion", index=False)
    annual = rev[rev.k == 1].set_index("period").slope
    result.log("one-year persistence slope (1 - annual reversion):", annual.round(3).to_dict())
    result.show(pers_k.unstack(0).loc[[1, 3, 5, 10]] if 10 in pers_k.index.get_level_values(1) else pers_k)
    return result, pers, rev, fin


def leadership(fin):
    fin = fin.copy()
    result = Results()
    fin["ind_year"] = fin.sic + "_" + fin.year.astype(str)
    nfirm = fin.groupby("ind_year").revenue.transform("size")
    fin["share"] = fin.revenue / fin.groupby("ind_year").revenue.transform("sum")
    fin["rank"] = fin.groupby("ind_year").revenue.rank(ascending=False, method="first")
    base = fin[nfirm >= 3]
    lead = base[base["rank"] == 1][["cik", "sic", "year", "share", "entityName"]]
    H = 5
    rows = []
    for _, r in lead.iterrows():
        t2 = r.year + H
        if t2 > fin.year.max(): continue
        ind_t2 = fin[(fin.sic == r.sic) & (fin.year == t2)]
        if len(ind_t2) < 3: continue
        me = ind_t2[ind_t2.cik == r.cik]
        status = "gone" if me.empty else ("still leader" if me["rank"].iloc[0] == 1 else "lost lead")
        rows.append({"cik": r.cik, "firm": r.entityName, "sic": r.sic, "base": r.year, "share": r.share,
                     "dominant": r.share >= 0.5, "status": status})
    lp = pd.DataFrame(rows)
    result.table(lp, "h3b_leader_persistence", index=False)
    by = (pd.crosstab([lp.base], lp.status, normalize="index") * 100).reindex(columns=["still leader", "lost lead", "gone"]).fillna(0)
    by["n"] = lp.groupby("base").size()
    dom = (pd.crosstab(lp.dominant, lp.status, normalize="index") * 100).reindex(columns=["still leader", "lost lead", "gone"]).round(1)
    pre_post = (pd.crosstab(np.where(lp.base <= 2014, "base 2011-2014", "base 2015-2020"), lp.status, normalize="index") * 100).round(1)
    result.log("By leader type (share >= 50% = dominant):"); result.log(dom.to_string()); result.log(); result.log(pre_post.to_string())
    result.show(by.round(1))
    return result, H, by, dom, lp, pre_post, fin


def survival(pf):
    result = Results()
    names = pf.sort_values("year").groupby("cik").entityName.last()
    rank = pf.assign(r=pf.groupby("year").val.rank(ascending=False, method="first")).pivot_table(index="cik", columns="year", values="r")
    END = int(pf.year.max())
    top14 = rank.index[rank[2014] <= 20]
    t20 = pd.DataFrame({"firm": names[top14].values, "rank_2014": rank.loc[top14, 2014].values,
                        f"rank_{END}": rank.loc[top14, END].values}, index=top14).sort_values("rank_2014")
    t20["still_top20"] = t20[f"rank_{END}"] <= 20
    result.table(t20, "h3c_top20_2014", index=False)
    surv = []
    for t in range(2011, END - 4):
        a, b = rank.index[rank[t] <= 20], rank.index[rank[t + 5] <= 20]
        a10, b10 = rank.index[rank[t] <= 10], rank.index[rank[t + 5] <= 10]
        surv.append({"base": t, "top20_survive": len(a.intersection(b)) / 20, "top10_survive": len(a10.intersection(b10)) / 10})
    surv = pd.DataFrame(surv); result.table(surv, "h3c_top_survival", index=False)
    result.log(f"Of the 2014 top 20, {t20.still_top20.sum()} are in the top 20 in {END}.")
    result.log(surv.round(2).to_string(index=False))
    result.show(t20)
    return result, END, names, rank, surv, t20, top14


def payback(END, cf, names, pf, sic):
    result = Results()
    v14 = transforms.value_near(pf, 2014, (0, -1, 1))
    vEND = transforms.value_near(pf, END, (0, -1))
    sic_f = pd.Series({c: sic.get(c, sic.get(next((o for o, n in transforms.SUCCESSOR.items() if transforms._final(o) == c), -1), np.nan)) for c in v14.index})
    nonfin = sic_f.dropna()
    nonfin = nonfin[~nonfin.str[:2].astype(int).between(60, 67)]
    big = v14.reindex(nonfin.index).dropna().nlargest(100)
    r = 0.08
    cfp = cf[cf.cik.isin(big.index)].copy()
    cfp["disc"] = (1 + r) ** -(cfp.year - 2014)
    agg = cfp.groupby("cik").agg(fcf_sum=("fcf", "sum"), pv_fcf=("fcf", lambda s: (s * cfp.loc[s.index, "disc"]).sum()), years=("year", "nunique"))
    pb = pd.DataFrame({"firm": names.reindex(big.index), "sic": nonfin.reindex(big.index), "value_2014_bn": big / 1e9}).join(agg)
    pb = pb[pb.years >= 8].copy()
    pb["payback"] = pb.fcf_sum / (pb.value_2014_bn * 1e9)
    pb["pv_payback"] = pb.pv_fcf / (pb.value_2014_bn * 1e9)
    pb["terminal_share"] = 1 - pb.pv_payback
    pb[f"value_{END}_bn"] = vEND.reindex(pb.index) / 1e9
    pb["value_multiple"] = pb[f"value_{END}_bn"] / pb.value_2014_bn
    s4 = pb.sic.astype(str)
    pb["tech"] = s4.str[:3].eq("357") | s4.astype(int).between(3661, 3679) | s4.str[:2].eq("48") | s4.str[:3].eq("737")
    pb = pb.sort_values("value_2014_bn", ascending=False)
    result.table(pb, "h3d_cashflow_payback")
    grp = pb.groupby("tech")[["payback", "pv_payback", "terminal_share", "value_multiple"]].median().rename(index={True: "tech", False: "other"})
    grp["n"] = pb.groupby("tech").size().rename(index={True: "tech", False: "other"})
    result.log(f"{len(pb)} firms with at least 8 years of cash flows"); result.log(grp.round(2).to_string())
    result.show(pb.head(25)[["firm", "value_2014_bn", "fcf_sum", "payback", "pv_payback", "terminal_share", "value_multiple", "tech"]].assign(
        fcf_sum=lambda d: (d.fcf_sum / 1e9).round(0)).round(2))
    return result, grp, pb


def summarize(END, dom, entrants, fin, grp, lp, pb, pers, pre_post, rev, surv, t20):
    result = Results()
    def _f(x):
        try: return round(float(x), 3)
        except Exception: return None
    k_tab = pers.groupby(["period", "k"])[["still_top_decile", "below_median", "gone"]].mean()
    summary = {
        "n_firm_years": int(len(fin)),
        "top_decile": {f"{p}|k={k}": {c: _f(v) for c, v in row.items()} for (p, k), row in k_tab.iterrows() if k in (1, 3, 5, 10)},
        "reversion_slopes": {f"{r_.period}|k={r_.k}": [_f(r_.slope), _f(r_.se)] for r_ in rev.itertuples() if r_.k in (1, 3, 5, 10)},
        "leaders_by_type": dom.reset_index().astype({"dominant": str}).to_dict("records"),
        "leaders_pre_post": pre_post.reset_index().rename(columns={"row_0": "period"}).to_dict("records"),
        "leaders_n": int(len(lp)),
        "top20_2014_still": int(t20.still_top20.sum()), "end_year": END,
        "top20_new_entrants": entrants,
        "top20_2014": t20[["firm", "rank_2014", f"rank_{END}"]].to_dict("records"),
        "top_survival": surv.round(2).to_dict("records"),
        "payback_by_group": grp.round(3).reset_index().to_dict("records"),
        "payback_top10": pb.head(10)[["firm", "value_2014_bn", "pv_payback", "terminal_share", "value_multiple", "tech"]].round(2).to_dict("records"),
    }

    result.log(json.dumps(summary, indent=1, default=str))
    return result, summary


def new_entrants(END, names, rank, top14):
    new_in = rank.index[(rank[END] <= 20) & ~rank.index.isin(top14)]
    entrants = [f"{names[c].title()[:24]} ({int(rank.loc[c, END])})" for c in rank.loc[new_in, END].sort_values().index]
    return entrants
