"""H5 indefinite optimism. Inputs are supplied by the caller."""
import json
import numpy as np
import pandas as pd
from ..results import Results


def ipo_eras(t15, t9):
    result = Results()
    eras = {"1980-1994": (1980, 1994), "1995-2000 (dot-com)": (1995, 2000), "2001-2013": (2001, 2013),
            "2014-2021 (after the book)": (2014, 2021), "2022-2025": (2022, 2025)}
    def wavg(d): return (d.pct_eps_negative * d.n_ipos).sum() / d.n_ipos.sum()
    era = pd.DataFrame([{"era": k, "n_ipos": int(t9[(t9.year >= a) & (t9.year <= b)].n_ipos.sum()),
                         "pct_unprofitable": wavg(t9[(t9.year >= a) & (t9.year <= b)]),
                         "spacs": int(t15[(t15.year >= a) & (t15.year <= b)].n_spacs.sum()),
                         "spac_proceeds_bn": t15[(t15.year >= a) & (t15.year <= b)].proceeds_bn.sum()}
                        for k, (a, b) in eras.items()])
    result.table(era, "h5a_eras", index=False)
    result.log("Years with 75% or more loss-making IPOs:", t9[t9.pct_eps_negative >= 75].year.tolist())
    result.show(era.round(1))
    return result, era


def cohorts(REVENUE_TAGS, pf, sec_frame, sic):
    result = Results()
    first = pf.sort_values("year").groupby("cik").first()
    first["sic"] = first.index.map(sic)
    spac = first.sic.eq("6770") | first.entityName.fillna("").str.contains(r"\bACQUISITION\b|\bSPAC\b|BLANK CHECK", case=False)
    coh = first[(first.year >= 2013) & (first.year <= 2022) & ~spac].copy()
    result.log(f"{len(first[(first.year >= 2013) & (first.year <= 2022)]):,} new filers 2013-2022; {int(spac[(first.year >= 2013) & (first.year <= 2022)].sum()):,} SPACs removed; {len(coh):,} kept")

    ni = {y: sec_frame("NetIncomeLoss", f"CY{y}").groupby("cik").val.last() for y in range(2013, 2026)}
    rev = {y: pd.concat([sec_frame(t, f"CY{y}") for t in REVENUE_TAGS]).groupby("cik").val.max() for y in range(2013, 2026)}
    num = lambda s: pd.to_numeric(s, errors="coerce").astype(float)
    ni = {y: num(s) for y, s in ni.items()}; rev = {y: num(s) for y, s in rev.items()}

    def get(d, cik, y):
        return d[y].get(cik, np.nan) if y in d else np.nan
    rows = []
    fpiv = pf.pivot_table(index="cik", columns="year", values="val", aggfunc="last")
    for cik, r in coh.iterrows():
        y = int(r.year)
        n0 = get(ni, cik, y); n0 = get(ni, cik, y + 1) if np.isnan(n0) else n0
        r0 = get(rev, cik, y); r0 = get(rev, cik, y + 1) if np.isnan(r0) else r0
        f0 = fpiv.at[cik, y]
        f3 = fpiv.at[cik, y + 3] if (y + 3) in fpiv.columns else np.nan
        if np.isnan(f3) and (y + 2) in fpiv.columns and (y + 4) in fpiv.columns:
            f3 = fpiv.at[cik, y + 4] if not np.isnan(fpiv.at[cik, y + 4]) else np.nan
        n3 = get(ni, cik, y + 3)
        rows.append({"cik": cik, "name": r.entityName, "cohort": y, "sic": r.sic, "float0": f0, "ni0": n0, "rev0": r0,
                     "float3": f3, "ni3": n3})
    c = pd.DataFrame(rows).dropna(subset=["ni0"])
    c["loss_on_arrival"] = c.ni0 < 0
    c["pre_revenue"] = c.rev0.fillna(0) < 1e6
    c["small"] = c.rev0.fillna(0) < 1e8
    c["survived3"] = c.float3.notna()
    c["mult3"] = c.float3 / c.float0
    c["profitable3"] = c.ni3 > 0
    result.table(c, "h5b_sec_cohorts", index=False)
    result.log(f"{len(c):,} new filers with net income on arrival; {c.loss_on_arrival.mean():.0%} were losing money")
    return result, c


def outcomes(c, t9):
    result = Results()
    by_year = c.groupby("cohort").agg(n=("cik", "size"), pct_loss=("loss_on_arrival", "mean"))
    by_year["pct_loss"] *= 100
    by_year["ritter_pct"] = t9.set_index("year").pct_eps_negative.reindex(by_year.index)
    def outcome(g):
        s = g[g.survived3]
        return pd.Series({"n": len(g), "survived_3y_pct": 100 * g.survived3.mean(),
                          "median_value_multiple_survivors": s.mult3.median(),
                          "share_survivors_up_pct": 100 * (s.mult3 > 1).mean(),
                          "profitable_after_3y_pct": 100 * g.profitable3.mean()})
    out = c.groupby([c.small.map({True: "Revenue < $100m", False: "Revenue >= $100m"}),
                     c.loss_on_arrival.map({True: "Losing money", False: "Profitable"})]).apply(outcome)
    out_all = c.groupby(c.loss_on_arrival.map({True: "Losing money", False: "Profitable"})).apply(outcome)
    result.table(out, "h5b_outcomes_by_size"); result.table(out_all, "h5b_outcomes")
    result.log(by_year.round(1).to_string()); result.log(); result.log(out_all.round(2).to_string())
    result.show(out.round(2))
    return result, by_year, out, out_all


def clean_energy(SYNTHETIC, energy, yahoo_close):
    result = Results()
    if SYNTHETIC:
        solar = pd.Series(np.geomspace(30, 2800, 16), index=range(2010, 2026))
    else:
        e = energy()
        w = e[e.country == "World"].set_index("year")
        solar = w.solar_electricity.dropna()
        result.log(f"World solar generation: {solar.get(2007, np.nan):.0f} TWh (2007), {solar[2014]:.0f} TWh (2014), "
              f"{solar.iloc[-1]:.0f} TWh ({solar.index[-1]}); share of electricity {w.solar_share_elec.get(2014):.1f}% -> {w.solar_share_elec.dropna().iloc[-1]:.1f}%")

    CLEAN = {"PBW": "WilderHill Clean Energy ETF", "ICLN": "iShares Global Clean Energy", "TAN": "Invesco Solar ETF",
             "QCLN": "First Trust NASDAQ Clean Edge", "FSLR": "First Solar", "CSIQ": "Canadian Solar", "JKS": "JinkoSolar",
             "ENPH": "Enphase Energy", "SEDG": "SolarEdge", "RUN": "Sunrun", "SPY": "S&P 500 (SPY)", "QQQ": "Nasdaq-100 (QQQ)"}
    px = {t: yahoo_close(t) for t in CLEAN}
    END = px["SPY"].index.max()
    def mult(s, start):
        s = s.dropna(); s = s.loc[s.index >= start]
        if len(s) < 20: return np.nan, None
        return s.iloc[-1] / s.iloc[0], s.index[0]
    rows = []
    for t, name in CLEAN.items():
        for lab, start in [("since book (16 Sep 2014)", pd.Timestamp("2014-09-16")), ("since end-2007 peak", pd.Timestamp("2007-12-31"))]:
            m, s0 = mult(px[t], start)
            if s0 is None: continue
            spy_m, _ = mult(px["SPY"], s0)
            rows.append({"ticker": t, "name": name, "window": lab, "start": s0.date(), "multiple": m, "vs_spy": m / spy_m,
                         "cagr_pct": 100 * (m ** (365.25 / (END - s0).days) - 1)})
    ct = pd.DataFrame(rows); result.table(ct, "h5c_cleantech_returns", index=False)
    result.show(ct.pivot_table(index=["ticker", "name"], columns="window", values=["multiple", "vs_spy"]).round(2))
    return result, CLEAN, ct, px, solar


def summarize(by_year, c, ct, era, out, out_all, solar, t16, t9):
    result = Results()
    def rec(df):
        return json.loads(df.round(3).to_json(orient="records", date_format="iso"))
    summary = {
        "eras": rec(era),
        "ritter_peak_years": t9[t9.pct_eps_negative >= 75][["year", "pct_eps_negative"]].values.tolist(),
        "ritter_t16b": rec(t16),
        "sec_cohorts_n": int(len(c)), "sec_pct_loss": round(float(c.loss_on_arrival.mean() * 100), 1),
        "sec_by_year": json.loads(by_year.round(1).to_json(orient="index")),
        "sec_outcomes": json.loads(out_all.round(2).to_json(orient="index")),
        "sec_outcomes_by_size": {f"{a}|{b}": v for (a, b), v in out.round(2).to_dict("index").items()},
        "solar_twh": {int(k): round(float(v), 1) for k, v in solar.loc[2007:].items()},
        "cleantech": rec(ct),
    }

    result.log(json.dumps(summary, indent=1, default=str)[:6000])
    return result, summary
