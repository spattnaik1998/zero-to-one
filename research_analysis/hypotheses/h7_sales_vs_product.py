"""H7 sales vs product. Inputs are supplied by the caller."""
import json
import numpy as np
import pandas as pd
from ..results import Results
from .. import statistics, transforms


def firm_sample(fin, rd, sga, sm):
    result = Results()
    d = fin.merge(sm, on=["cik", "year"], how="left").merge(rd, on=["cik", "year"], how="left").merge(sga, on=["cik", "year"], how="left")
    s4 = d.sic.astype(int)
    d["software"] = s4.between(7370, 7379)
    d["sector"] = np.select([s4.between(7370, 7379), s4.between(2833, 2836) | s4.between(3841, 3851) | s4.between(8000, 8099),
                             s4.between(3570, 3579) | s4.between(3660, 3679)],
                            ["Software and internet", "Pharma, biotech, medical", "Hardware and electronics"], "Other")
    d, both = transforms.expense_intensity(d)
    result.log(f"{len(d):,} firm-years in the panel; {d.sm.notna().sum():,} report sales and marketing, {d.rd.notna().sum():,} report R&D; "
          f"{len(both):,} report both ({both.cik.nunique():,} firms)")
    result.show(both.groupby("sector").agg(firm_years=("cik", "size"), firms=("cik", "nunique")))
    return result, both, d


def intensity(both):
    result = Results()
    med = both.groupby(["sector", "year"])[["sm_int", "rd_int"]].median().mul(100)
    share_sm_gt_rd = both.assign(sm_gt=both.sm > both.rd).groupby(["sector", "year"]).sm_gt.mean().mul(100)
    tab = med.join(share_sm_gt_rd.rename("pct_firms_sm_above_rd")).round(1)
    result.table(tab, "h7a_intensity_by_sector_year")
    by_sector = both.groupby("sector").agg(median_sm_pct=("sm_int", lambda x: 100 * x.median()), median_rd_pct=("rd_int", lambda x: 100 * x.median()),
                                           pct_firms_sm_above_rd=("sm", lambda x: 100 * (x > both.loc[x.index, "rd"]).mean()))
    sw = both[both.software]
    big = sw.groupby("cik").revenue.max() >= 1e9
    sw_big = sw[sw.cik.isin(big[big].index)]
    result.log("Software firms with revenue of $1bn or more (in any year):",
          f"median S&M {100 * sw_big.sm_int.median():.1f}% of revenue, R&D {100 * sw_big.rd_int.median():.1f}%; "
          f"S&M above R&D in {100 * (sw_big.sm > sw_big.rd).mean():.0f}% of firm-years")
    result.show(by_sector.round(1))
    return result, big, by_sector, med, sw_big


def growth(both, d):
    both = both.copy()
    result = Results()
    both = both.sort_values(["cik", "year"])
    nxt = d.set_index(["cik", "year"]).revenue
    both["rev_next"] = [nxt.get((c, y + 1), np.nan) for c, y in zip(both.cik, both.year)]
    both["g_next"] = np.log(both.rev_next / both.revenue)
    both["log_rev"] = np.log(both.revenue)
    both["ind_year"] = both.sic + "_" + both.year.astype(str)
    g = both[both.g_next.between(-2, 2) & both.sm_int.between(0, 2) & both.rd_int.between(0, 2)]
    rows = []
    for lab, sub in [("all", g), ("software and internet", g[g.software]),
                     ("all, 2011-2014", g[g.year <= 2014]), ("all, 2015+", g[g.year >= 2015])]:
        t = statistics.fe_ols(sub, "g_next", ["sm_int", "rd_int", "log_rev"], ["ind_year"], "cik")
        for x in ["sm_int", "rd_int"]:
            rows.append({"sample": lab, "x": x, **t.loc[x, ["coef", "se", "p", "n", "clusters"]].to_dict()})
    gr = pd.DataFrame(rows)
    for c in ["coef", "se", "p", "n", "clusters"]: gr[c] = pd.to_numeric(gr[c])
    result.table(gr, "h7b_growth_regressions", index=False)
    result.show(gr.round(4))
    return result, both, gr


def efficiency(big, both, d):
    both = both.copy()
    result = Results()
    prev = d.set_index(["cik", "year"])
    both["rev_prev"] = [prev.revenue.get((c, y - 1), np.nan) for c, y in zip(both.cik, both.year)]
    both["sm_prev"] = [prev.sm.get((c, y - 1), np.nan) for c, y in zip(both.cik, both.year)]
    both["efficiency"] = (both.revenue - both.rev_prev) / both.sm_prev
    eff = both[both.software & both.sm_prev.gt(0)].copy()
    eff = eff[eff.efficiency.between(-5, 10)]
    eff_y = eff.groupby("year").efficiency.agg(["median", "size"]).rename(columns={"size": "n"})
    eff_big = eff[eff.cik.isin(big[big].index)].groupby("year").efficiency.median().rename("median_rev_1bn_plus")
    eff_y = eff_y.join(eff_big)
    result.table(eff_y, "h7c_sales_efficiency")
    return result, eff_y, both


def valuation(both, pf):
    result = Results()
    pfv = pf.set_index(["cik", "year"]).val
    v = both.copy()
    v["float"] = [pfv.get((c, y), np.nan) for c, y in zip(v.cik, v.year)]
    v["log_ps"] = np.log(v["float"] / v.revenue)
    v["g_now"] = np.log(v.revenue / v.rev_prev)
    v = v.replace([np.inf, -np.inf], np.nan).dropna(subset=["log_ps", "g_now", "op_margin"])
    v = v[v.g_now.between(-2, 2) & v.sm_int.between(0, 2) & v.rd_int.between(0, 2)]
    rows = []
    for lab, sub in [("all", v), ("software and internet", v[v.software])]:
        t = statistics.fe_ols(sub, "log_ps", ["sm_int", "rd_int", "g_now", "op_margin"], ["ind_year"], "cik")
        for x in ["sm_int", "rd_int", "g_now", "op_margin"]:
            rows.append({"sample": lab, "x": x, **t.loc[x, ["coef", "se", "p", "n", "clusters"]].to_dict()})
    vr = pd.DataFrame(rows)
    for c in ["coef", "se", "p", "n", "clusters"]: vr[c] = pd.to_numeric(vr[c])
    result.table(vr, "h7d_valuation_regressions", index=False)
    result.show(vr.round(4))
    return result, vr


def summarize(both, by_sector, eff_y, gr, med, sw_big, vr):
    result = Results()
    rec = lambda df: json.loads(df.round(4).to_json(orient="records"))
    summary = {
        "n_both": int(len(both)), "firms_both": int(both.cik.nunique()),
        "by_sector": json.loads(by_sector.round(2).to_json(orient="index")),
        "software_1bn": {"median_sm_pct": round(100 * float(sw_big.sm_int.median()), 2), "median_rd_pct": round(100 * float(sw_big.rd_int.median()), 2),
                         "pct_sm_above_rd": round(100 * float((sw_big.sm > sw_big.rd).mean()), 1), "firms": int(sw_big.cik.nunique())},
        "software_median_by_year": json.loads(med.loc["Software and internet"].round(2).to_json(orient="index")),
        "growth_regressions": rec(gr), "valuation_regressions": rec(vr),
        "efficiency": json.loads(eff_y.round(3).to_json(orient="index")),
    }

    result.log(json.dumps(summary, indent=1, default=str)[:5000])
    return result, summary
