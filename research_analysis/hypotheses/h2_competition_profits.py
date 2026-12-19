"""H2 competition profits. Inputs are supplied by the caller."""
import json
import numpy as np
import pandas as pd
from ..results import Results
from .. import statistics, transforms


def census_inputs(census_get):
    result = Results()
    def first_ok(dataset, variants, name):
        errs = []
        for v in variants:
            try:
                return census_get(dataset, v, name)
            except Exception as e:
                errs.append(str(e)[:250])
        raise RuntimeError(f"All query forms failed for {dataset}:\n" + "\n".join(errs))

    def concentration(year):
        nv = f"NAICS{year}"
        base = {"get": f"{nv},{nv}_LABEL,CONCENFI,CONCENFI_LABEL,VAL_PCT,HHI,RCPTOT,FIRM", "for": "us:*"}
        d = first_ok(f"{year}/ecnsize", [{**base, "SECTOR": "31-33"}, base, {**base, nv: "*"}], f"concen_{year}")
        d = d.rename(columns={nv: "naics"})
        lab = d.get("CONCENFI_LABEL", d["CONCENFI"]).astype(str)
        cr4 = d[lab.str.contains("4 largest") | (d.CONCENFI == "002")].groupby("naics").VAL_PCT.first()
        hhi = pd.to_numeric(d.HHI, errors="coerce").groupby(d.naics).max()
        out = pd.DataFrame({"cr4": pd.to_numeric(cr4, errors="coerce"), "hhi": hhi})
        out = out[out.index.astype(str).str.len() == 6]                          # 6-digit industries only
        return out.dropna(how="all")

    def asm():
        base = {"get": "NAICS2017,YEAR,RCPTOT,VALADD,PAYANN,CSTMTOT", "for": "us:*"}
        frames = []
        for ds in ["timeseries/asm/benchmark2022", "timeseries/asm/benchmark2017"]:
            try:
                frames.append(first_ok(ds, [base, {**base, "time": "from 2012 to 2022"}], ds.split("/")[-1]))
            except Exception as e:
                result.log("skipped", ds, "->", str(e)[:200])
        d = pd.concat(frames).rename(columns={"NAICS2017": "naics"})
        for c in ["RCPTOT", "VALADD", "PAYANN", "CSTMTOT"]:
            d[c] = pd.to_numeric(d[c], errors="coerce")
        d["year"] = pd.to_numeric(d.get("YEAR", d.get("time")), errors="coerce")
        d = d[d.naics.astype(str).str.len() == 6].drop_duplicates(["naics", "year"], keep="first")
        d["pcm"] = (d.VALADD - d.PAYANN) / d.RCPTOT
        return d[(d.RCPTOT > 0) & d.pcm.between(-0.5, 1)]

    con = {y: concentration(y) for y in (2017, 2022)}
    m = asm()
    result.log({y: len(c) for y, c in con.items()}, "industries with concentration;", m.year.value_counts().sort_index().to_dict())
    return result, con, m


def industry_margins(con, m):
    result = Results()
    def year_near(df, y):
        yrs = sorted(df.year.unique()); best = min(yrs, key=lambda v: abs(v - y))
        return df[df.year == best].set_index("naics"), best

    rows = []
    for y in (2017, 2022):
        mm, yy = year_near(m, y)
        j = con[y].join(mm[["pcm", "RCPTOT"]], how="inner").assign(census_year=y, asm_year=yy)
        rows.append(j)
        result.log(f"{y}: {len(j)} industries matched (ASM year {yy})")
    xs = pd.concat(rows).reset_index().rename(columns={"index": "naics"})
    xs["log_hhi"] = np.log(xs.hhi.clip(lower=1))
    result.table(xs, "h2a_industry_cross_section", index=False)

    res = []
    for y, g in xs.groupby("census_year"):
        for x in ["log_hhi", "cr4"]:
            gg = g.dropna(subset=[x, "pcm"])
            t = statistics.fe_ols(gg.assign(c=range(len(gg))), "pcm", [x], [], "c")
            res.append({"year": y, "x": x, "coef": t.loc[x, "coef"], "se": t.loc[x, "se"], "p": t.loc[x, "p"], "n": len(gg),
                        "spearman": gg[[x, "pcm"]].corr("spearman").iloc[0, 1]})
    cs = pd.DataFrame(res); result.table(cs, "h2a_cross_section_slopes", index=False)
    result.show(cs.round(4))
    return result, cs, xs


def first_differences(xs):
    result = Results()
    w = xs.pivot_table(index="naics", columns="census_year", values=["cr4", "log_hhi", "pcm"])
    fd = pd.DataFrame({"d_cr4": w["cr4"][2022] - w["cr4"][2017], "d_log_hhi": w["log_hhi"][2022] - w["log_hhi"][2017],
                       "d_pcm": w["pcm"][2022] - w["pcm"][2017]}).dropna()
    fdr = []
    for x in ["d_cr4", "d_log_hhi"]:
        g = fd.dropna(subset=[x]); t = statistics.fe_ols(g.assign(c=range(len(g))), "d_pcm", [x], [], "c")
        fdr.append({"x": x, "coef": t.loc[x, "coef"], "se": t.loc[x, "se"], "p": t.loc[x, "p"], "n": len(g)})
    fdr = pd.DataFrame(fdr); result.table(fdr, "h2a_first_differences", index=False)
    result.log(f"{len(fd)} industries in both years; median change in CR4: {fd.d_cr4.median():+.1f} pts")
    result.show(fdr.round(4))
    return result, fd, fdr


def firm_sample(raw, sic):
    result = Results()
    fin, dropped = transforms.competition_sample(raw, sic)
    result.log("dropped for revenue scale errors:", len(dropped), "firm-years:", ", ".join(sorted(dropped.entityName.str.title().unique())[:8]))
    result.log(f"{len(fin):,} firm-years, {fin.cik.nunique():,} firms, {fin.sic.nunique()} SIC industries, {fin.year.min()}-{fin.year.max()}")
    result.show(fin.groupby("year").size().to_frame("firms").T)
    return result, fin


def regressions(fin):
    result = Results()
    specs = {
        "share":                     (["share"], ["ind_year"]),
        "leader":                    (["leader"], ["ind_year"]),
        "dominant (>=50%)":          (["dominant"], ["ind_year"]),
        "share, pre vs post 2014":   (["share", "share_x_post"], ["ind_year"]),
        "share + size, sector-year": (["share", "log_rev"], ["sector_year"]),
    }
    out = []
    for dep in ["op_margin", "roa"]:
        for lab, (xs_, fes) in specs.items():
            t = statistics.fe_ols(fin, dep, xs_, fes, "cik")
            for x in xs_:
                out.append({"outcome": dep, "spec": lab, "x": x, **t.loc[x, ["coef", "se", "p", "n", "clusters"]].to_dict()})
    reg = pd.DataFrame(out)
    for c in ["coef", "se", "p", "n", "clusters"]:
        reg[c] = pd.to_numeric(reg[c], errors="coerce")
    result.table(reg, "h2b_firm_regressions", index=False)
    result.show(reg.round(4))
    return result, reg


def airline_comparison(allfin, sic):
    allfin = allfin.copy()
    result = Results()
    BIGTECH = {1652044: "Alphabet", 1288776: "Alphabet", 320193: "Apple", 789019: "Microsoft", 1326801: "Meta", 1018724: "Amazon"}
    for c in ["revenue", "op_income", "net_income", "assets"]:
        allfin[c] = pd.to_numeric(allfin[c], errors="coerce").astype(float)
    allfin["sic"] = allfin.cik.map(sic)
    air = allfin[allfin.sic == "4512"]
    bt = allfin[allfin.cik.isin(BIGTECH)]
    result.log("Airlines found:", ", ".join(sorted(air.groupby("cik").entityName.last().str.title().unique())[:15]))
    result.log("Big tech found:", ", ".join(sorted(bt.groupby("cik").entityName.last().unique())))
    agg = lambda d: (d.groupby("year").op_income.sum() / d.groupby("year").revenue.sum() * 100)
    cmpm = pd.DataFrame({"airlines_op_margin_pct": agg(air), "bigtech_op_margin_pct": agg(bt),
                         "airlines_op_income_bn": air.groupby("year").op_income.sum() / 1e9,
                         "bigtech_op_income_bn": bt.groupby("year").op_income.sum() / 1e9,
                         "n_airlines": air.groupby("year").size()})
    for nm in sorted(set(BIGTECH.values())):
        d = bt[bt.cik.map(BIGTECH) == nm]; cmpm[f"{nm}_op_margin_pct"] = (d.groupby("year").op_income.sum() / d.groupby("year").revenue.sum() * 100)
    result.table(cmpm, "h2c_airlines_vs_bigtech")
    result.show(cmpm.round(1))
    return result, cmpm


def summarize(cmpm, cs, fdr, fin, reg):
    result = Results()
    def pick(o, sp, x):
        r = reg[(reg.outcome == o) & (reg.spec == sp) & (reg.x == x)]
        return None if r.empty else {k: round(float(r.iloc[0][k]), 4) for k in ["coef", "se", "p"]}

    def _num(c):
        try:
            return pd.to_numeric(c)
        except (ValueError, TypeError):
            return c
    rnd = lambda df, d=4: df.apply(_num).round(d)
    bins_tab = fin.groupby("share_bin", observed=True).agg(n=("margin_dm", "size"), mean_margin=("op_margin", "mean"),
                                                           median_margin_vs_industry=("margin_dm", "median"))
    summary = {
        "census_cross_section": rnd(cs).to_dict("records"),
        "census_first_diff": rnd(fdr).to_dict("records"),
        "n_firm_years": int(len(fin)), "n_firms": int(fin.cik.nunique()),
        "opm_share": pick("op_margin", "share", "share"),
        "opm_leader": pick("op_margin", "leader", "leader"),
        "opm_dominant": pick("op_margin", "dominant (>=50%)", "dominant"),
        "opm_share_pre": pick("op_margin", "share, pre vs post 2014", "share"),
        "opm_share_post_interaction": pick("op_margin", "share, pre vs post 2014", "share_x_post"),
        "opm_share_given_size_sector": pick("op_margin", "share + size, sector-year", "share"),
        "opm_size_given_share_sector": pick("op_margin", "share + size, sector-year", "log_rev"),
        "roa_share": pick("roa", "share", "share"),
        "roa_leader": pick("roa", "leader", "leader"),
        "roa_share_given_size_sector": pick("roa", "share + size, sector-year", "share"),
        "share_bins": rnd(bins_tab, 3).reset_index().astype({"share_bin": str}).to_dict("records"),
        "airlines_vs_bigtech_margin": cmpm[["airlines_op_margin_pct", "bigtech_op_margin_pct"]].astype(float).round(1).to_dict("index"),
    }

    result.log(json.dumps(summary, indent=1, default=str))
    return result, summary


def margin_bands(fin):
    fin = fin.copy()
    fin["margin_dm"] = fin.op_margin - fin.groupby("ind_year").op_margin.transform("mean")
    bins = [0, .01, .02, .05, .1, .2, .35, .5, .75, 1.0001]
    labels = ["<1%", "1-2%", "2-5%", "5-10%", "10-20%", "20-35%", "35-50%", "50-75%", ">75%"]
    fin["share_bin"] = pd.cut(fin.share, bins, labels=labels, right=False)
    return fin
