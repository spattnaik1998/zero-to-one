"""H1 power law. Inputs are supplied by the caller."""
import json
import numpy as np
import pandas as pd
from ..results import Results
from .. import statistics, transforms


def coverage(fixes, panel):
    result = Results()
    # 2011 start: smaller filers only began tagging dei:EntityPublicFloat in mid-2011 (2010 has ~2,300 filers)
    result.table(fixes, "h1_scale_fixes", index=False)
    result.log("Scale-error repairs:", fixes.action.value_counts().to_dict())
    result.log(fixes.sort_values("val", ascending=False).head(8).assign(val_bn=lambda d: (d.val / 1e9).round(0))
          [["entityName", "year", "val_bn", "action"]].to_string(index=False))
    counts = panel.groupby("year").size()
    result.log(counts.to_string())

    # Late filers make the newest year incomplete. Use the last year with at least 90% of the prior three years' median count.
    END = transforms.h1_end_year(panel); BASE = 2014
    result.log(f"\nBase year {BASE}; end year {END} ({counts[END]:,} filers)")
    big = panel[panel.year == END].nlargest(5, "val")[["entityName", "val"]]
    result.log(big.assign(val_bn=lambda d: (d.val / 1e9).round(0)).drop(columns="val").to_string(index=False))
    return result, BASE, END


def distributions(BASE, END, panel):
    result = Results()
    rows, fits = [], {}
    for y, g in panel.groupby("year"):
        v = g.val.values
        f = statistics.tail_fit(v)
        cmp_ = statistics.compare_tails(f["fit"])
        f500 = statistics.tail_fit(v, xmin=np.sort(v)[-500])            # fixed tail: the 500 largest firms
        fits[y] = f
        rows.append({"year": y, "n_firms": len(v), "alpha_top500": f500["alpha"], "alpha_top500_se": f500["se"],
                     "alpha": f["alpha"], "alpha_se": f["se"],
                     "xmin_bn": f["xmin"] / 1e9, "n_tail": f["n_tail"],
                     "R_pl_vs_lognormal": cmp_["R_pl_vs_lognormal"], "p": cmp_["p"],
                     "top10_share": statistics.top_share(v, k=10), "top1pct_share": statistics.top_share(v, frac=0.01),
                     "total_float_tn": v.sum() / 1e12})
    dist = pd.DataFrame(rows).set_index("year")
    result.table(dist, "h1a_distribution_by_year")
    pre, post = dist.loc[2011:2014], dist.loc[2015:END]
    result.log(f"alpha, top 500: mean {pre.alpha_top500.mean():.2f} (2011-14) vs {post.alpha_top500.mean():.2f} (2015-{END})")
    result.log(f"alpha, MLE x_min: mean {pre.alpha.mean():.2f} (2011-14) vs {post.alpha.mean():.2f} (2015-{END})")
    result.log(f"top-10 share: {dist.top10_share[BASE]:.1%} in {BASE} -> {dist.top10_share[END]:.1%} in {END}")
    result.show(dist.round(3))
    return result, dist, fits, post, pre


def wealth_creation(BASE, END, panel):
    result = Results()
    # Nearest-year values: a filing can land outside one year's frames (e.g. Oracle has no 2025 frame value)
    a = transforms.value_near(panel, BASE, (0, -1, 1))
    b = transforms.value_near(panel, END, (0, -1))
    names = panel.sort_values("year").groupby("cik").entityName.last()
    surv = a.index.intersection(b.index)
    d_surv = (b[surv] - a[surv]).sort_values(ascending=False)
    exits = a.index.difference(b.index)
    entr = b.index.difference(a.index)

    def k_for_all(gains, total):
        c = np.cumsum(np.sort(gains)[::-1])
        tol = total * (1 - 1e-9)                      # cumsum vs sum rounding
        return int(np.argmax(c >= tol) + 1) if total > 0 and c[-1] >= tol else np.nan

    net_neutral = d_surv.sum()
    net_lower = d_surv.sum() - a[exits].sum()
    cohort_n = len(a)
    wc = pd.Series({
        "firms_2014": cohort_n, "survivors": len(surv), "exits": len(exits), "entrants": len(entr),
        "survivor_share_losing_pct": 100 * (d_surv < 0).mean(),
        "net_gain_neutral_tn": net_neutral / 1e12, "net_gain_lower_tn": net_lower / 1e12,
        "entrant_value_tn": b[entr].sum() / 1e12,
        "k_all_gain_neutral": k_for_all(d_surv.values, net_neutral),
        "k_all_gain_lower": k_for_all(d_surv.values, net_lower),
        "top10_share_of_net_neutral_pct": 100 * d_surv.head(10).sum() / net_neutral,
    })
    wc["k_pct_of_2014_cohort_neutral"] = 100 * wc.k_all_gain_neutral / cohort_n
    wc["k_pct_of_2014_cohort_lower"] = 100 * wc.k_all_gain_lower / cohort_n
    result.table(wc.to_frame("value"), "h1b_wealth_creation")
    top = pd.DataFrame({"firm": names[d_surv.index[:15]].values, "gain_bn": (d_surv.values[:15] / 1e9).round(0),
                        "cum_share_of_net_pct": (100 * d_surv.cumsum().values[:15] / net_neutral).round(1)})
    result.table(top, "h1b_top15_creators", index=False)
    result.log(wc.round(2).to_string()); result.show(top)
    return result, a, b, cohort_n, d_surv, net_lower, net_neutral, top, wc


def simulate_portfolios(a, b):
    result = Results()
    rng = np.random.default_rng(2014)
    def simulate(universe, exit_mult, n_port=20000, size=25):
        m = (b.reindex(universe) / a[universe]).fillna(exit_mult).values
        m = np.clip(m, 0, None)
        draws = m[rng.integers(0, len(m), (n_port, size))]
        best = draws.max(1); rest = draws.sum(1) - best; mult = draws.mean(1)
        q75 = mult >= np.quantile(mult, 0.75)
        return {"universe_n": len(universe), "exit_value": exit_mult,
                "P_best_ge_rest_all": (best >= rest).mean(), "P_best_ge_rest_top_quartile": (best >= rest)[q75].mean(),
                "median_best_share": np.median(best / draws.sum(1)), "median_portfolio_multiple": np.median(mult),
                "median_holding_multiple": np.median(m), "mean_holding_multiple": m.mean()}

    small = a[(a >= 25e6) & (a <= 500e6)].index
    large = a[a >= 10e9].index
    sim = pd.DataFrame([{**simulate(u, e), "universe": lab} for lab, u in [("small ($25m-$500m)", small), ("large (>$10bn)", large)]
                        for e in (0.0, 1.0)]).set_index(["universe", "exit_value"])
    result.table(sim, "h1c_portfolio_simulation")
    result.show(sim.round(3))
    return result, large, sim, small


def yc_outcomes(yc):
    result = Results()
    result.log(f"{len(yc):,} companies, batches {int(yc.batch_year.min())}-{int(yc.batch_year.max())}")
    result.log(yc.status.value_counts().to_string())
    mature = yc[yc.batch_year <= 2019]
    out = (pd.crosstab(mature.batch_year, mature.status, normalize="index") * 100)
    out = out.reindex(columns=["Public", "Acquired", "Active", "Inactive"]).fillna(0)
    result.table(out, "h1_yc_outcomes_by_year")
    result.show(out.round(1))
    return result, mature, out


def yc_tail(yc):
    result = Results()
    ts = yc[(yc.team_size >= 1) & (yc.batch_year <= 2019)].copy()
    f_yc = statistics.tail_fit(ts.team_size.values)
    c_yc = statistics.compare_tails(f_yc["fit"])
    by = ts.groupby("batch").agg(n=("team_size", "size"), total=("team_size", "sum"), best=("team_size", "max"),
                                 best_name=("team_size", lambda s: ts.loc[s.idxmax(), "name"]),
                                 year=("batch_year", "first"))
    by = by[by.n >= 20].sort_values("year")
    by["best_share"] = by.best / by.total
    by["best_ge_rest"] = by.best >= (by.total - by.best)
    result.table(by, "h1_yc_batches")
    yc_stats = {"n_companies": len(ts), "alpha": f_yc["alpha"], "alpha_se": f_yc["se"], "xmin": f_yc["xmin"],
                "R_pl_vs_lognormal": c_yc["R_pl_vs_lognormal"], "p": c_yc["p"],
                "top1pct_share_of_employees": statistics.top_share(ts.team_size, frac=0.01),
                "top_company_flag_share_of_firms": ts.top_company.mean(),
                "top_company_flag_share_of_employees": ts.loc[ts.top_company, "team_size"].sum() / ts.team_size.sum(),
                "batches": len(by), "share_batches_best_ge_rest": by.best_ge_rest.mean(),
                "median_best_share": by.best_share.median()}
    result.log(pd.Series(yc_stats).round(3).to_string())
    result.show(by[["n", "best_name", "best", "total", "best_share", "best_ge_rest"]].round(2))
    return result, by, f_yc, ts, yc_stats


def summarize(BASE, END, dist, out, post, pre, sim, top, wc, yc_stats):
    result = Results()
    summary = {
        "years": [int(dist.index.min()), int(END)],
        "alpha_top500_2011_14": round(pre.alpha_top500.mean(), 3), "alpha_top500_post": round(post.alpha_top500.mean(), 3),
        "alpha_top500_base_end": [round(dist.alpha_top500[BASE], 3), round(dist.alpha_top500[END], 3)],
        "alpha_2011_14": round(pre.alpha.mean(), 3), "alpha_post": round(post.alpha.mean(), 3),
        "alpha_base_end": [round(dist.alpha[BASE], 3), round(dist.alpha[END], 3)],
        "R_p_base_end": [[round(dist.R_pl_vs_lognormal[y], 2), round(dist.p[y], 3)] for y in (BASE, END)],
        "top10_share_base_end": [round(dist.top10_share[BASE], 4), round(dist.top10_share[END], 4)],
        "top1pct_share_base_end": [round(dist.top1pct_share[BASE], 4), round(dist.top1pct_share[END], 4)],
        "wealth_creation": {k: (None if pd.isna(v) else round(float(v), 3)) for k, v in wc.items()},
        "top5_creators": top.head(5).to_dict("records"),
        "portfolio_sim": sim.round(3).reset_index().to_dict("records"),
        "yc": {k: round(float(v), 3) for k, v in yc_stats.items()},
        "yc_outcomes_2005_2012_mean": out.loc[:2012].mean().round(1).to_dict(),
    }

    result.log(json.dumps(summary, indent=1, default=str))
    return result, summary
