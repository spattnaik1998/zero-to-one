"""H1 power law. Inputs are supplied by the caller."""
import numpy as np
from .. import statistics


def plot_ccdf(BASE, END, fits, panel, plt, tc):
    fig, ax = plt.subplots(figsize=(7.5, 5))
    for i, y in enumerate([BASE, END]):
        v = panel.loc[panel.year == y, "val"].values
        x, p = statistics.ccdf(v)
        ax.loglog(x / 1e9, p, color=tc.C[i], lw=1.8, label=f"{y}: {len(v):,} firms")
        f = fits[y]; xm = f["xmin"]; frac = (v >= xm).mean()
        xx = np.logspace(np.log10(xm), np.log10(v.max()), 50)
        ax.loglog(xx / 1e9, frac * (xx / xm) ** (1 - f["alpha"]), color=tc.C[i], ls="--", lw=1.2,
                  label=f"{y} fit: α = {f['alpha']:.2f} above ${xm/1e9:.1f}bn")
    ax.set_xlabel("Public float, $bn (log)"); ax.set_ylabel("Share of firms at least this large (log)")
    ax.set_title("US public companies by size", loc="left"); ax.legend(loc="lower left")
    fig.tight_layout(); tc.save_fig(fig, "h1_fig1_ccdf")


def plot_concentration(BASE, dist, plt, tc):
    fig, axes = plt.subplots(1, 2, figsize=(11, 3.8))
    ax = axes[0]
    ax.plot(dist.index, dist.alpha_top500, color=tc.C[0], marker="o", ms=5, label="Top 500 firms (fixed tail)")
    ax.fill_between(dist.index, dist.alpha_top500 - 1.96 * dist.alpha_top500_se, dist.alpha_top500 + 1.96 * dist.alpha_top500_se,
                    color=tc.C[0], alpha=0.15)
    ax.plot(dist.index, dist.alpha, color=tc.GREY, marker="o", ms=3, lw=1, label="MLE-chosen x_min (reference)")
    ax.legend(loc="lower left", fontsize=8)
    ax.axhline(2, color=tc.GREY, ls=":", lw=1); ax.text(dist.index[0], 2.005, "Zipf (α = 2)", fontsize=8, color=tc.MUTED, va="bottom")
    ax.set_title("Tail exponent α (lower = heavier tail), 95% CI", loc="left")
    ax = axes[1]
    ax.plot(dist.index, dist.top10_share * 100, color=tc.C[1], marker="o", ms=5, label="Top 10 firms")
    ax.plot(dist.index, dist.top1pct_share * 100, color=tc.C[2], marker="o", ms=5, label="Top 1% of firms")
    ax.set_ylabel("% of total public float"); ax.legend(loc="upper left")
    ax.set_title("Share of total public float", loc="left")
    for a in axes:
        a.axvline(BASE + 0.7, color=tc.GREY, lw=0.9); a.text(BASE + 0.8, a.get_ylim()[1], " book", fontsize=8, color=tc.MUTED, va="top")
    fig.tight_layout(); tc.save_fig(fig, "h1_fig2_concentration")


def plot_wealth(BASE, END, cohort_n, d_surv, net_lower, net_neutral, plt, tc, wc):
    cum = 100 * d_surv.cumsum().values / net_neutral
    rank = np.arange(1, len(cum) + 1)
    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.semilogx(rank, cum, color=tc.C[0], lw=2, label="Exits neutral (worth 2014 value)")
    ax.semilogx(rank, 100 * d_surv.cumsum().values / net_lower, color=tc.C[1], lw=1.6, ls="--",
                label="Lower bound (exits worth 0)")
    ax.axhline(100, color=tc.INK, lw=0.8, ls=":")
    for kk, col in [(wc.k_all_gain_neutral, tc.C[0]), (wc.k_all_gain_lower, tc.C[1])]:
        if not np.isnan(kk):
            ax.axvline(kk, color=col, lw=0.8, alpha=0.6)
            ax.annotate(f"k = {int(kk)} firms\n({100*kk/cohort_n:.1f}% of {cohort_n:,})", (kk, 100), xytext=(6, -30),
                        textcoords="offset points", fontsize=8.5)
    ax.set_xlabel("Firms ranked by dollar gain (log)"); ax.set_ylabel("Cumulative % of the cohort's net gain")
    ax.set_title(f"Who created the wealth? Firms public in {BASE}, tracked to {END}", loc="left")
    ax.legend(loc="lower right"); fig.tight_layout(); tc.save_fig(fig, "h1_fig3_wealth_creation")


def plot_simulation(a, b, large, plt, small, tc):
    fig, ax = plt.subplots(figsize=(8, 4))
    for i, (lab, u) in enumerate([("Small firms, $25m-$500m in 2014", small), ("Large firms, >$10bn in 2014", large)]):
        m = np.clip((b.reindex(u) / a[u]).fillna(0.0).values, 0, None)
        d = m[np.random.default_rng(1).integers(0, len(m), (20000, 25))]
        s = d.max(1) / np.where(d.sum(1) > 0, d.sum(1), np.nan)
        ax.hist(s[~np.isnan(s)] * 100, bins=np.linspace(0, 100, 51), color=tc.C[i], alpha=0.55, label=lab)
    ax.axvline(50, color=tc.INK, ls=":", lw=1); ax.text(51, ax.get_ylim()[1] * 0.92, "best ≥ rest combined", fontsize=8.5)
    ax.set_xlabel("Best holding's share of portfolio value in the end year, % (exits = 0)")
    ax.set_ylabel("Simulated portfolios"); ax.legend(loc="upper right")
    ax.set_title("25-stock portfolios bought in 2014", loc="left"); fig.tight_layout(); tc.save_fig(fig, "h1_fig4_portfolios")


def plot_outcomes(mature, out, plt, tc):
    fig, ax = plt.subplots(figsize=(9, 4))
    bottom = np.zeros(len(out))
    cols = {"Public": tc.C[0], "Acquired": tc.C[2], "Active": tc.C[3], "Inactive": tc.GREY}
    for s in out.columns:
        ax.bar(out.index, out[s], bottom=bottom, color=cols[s], label=s, width=0.8, edgecolor="white", linewidth=1)
        bottom += out[s].values
    n = mature.groupby("batch_year").size()
    for x, v in n.items(): ax.text(x, 101, f"{v}", ha="center", fontsize=7, color=tc.MUTED)
    ax.set_ylim(0, 108); ax.set_ylabel("% of batch"); ax.set_xlabel("Batch year (n above bars)")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.17), ncol=4)
    ax.set_title("YC company status as recorded in the directory", loc="left")
    fig.tight_layout(); tc.save_fig(fig, "h1_fig5_yc_outcomes")


def plot_batches(by, f_yc, plt, tc, ts):
    fig, axes = plt.subplots(1, 2, figsize=(11, 4))
    x, p = statistics.ccdf(ts.team_size.values)
    axes[0].loglog(x, p, color=tc.C[0], lw=1.8, label=f"{len(ts):,} companies, batches to 2019")
    xm = f_yc["xmin"]; frac = (ts.team_size >= xm).mean(); xx = np.logspace(np.log10(xm), np.log10(x.max()), 40)
    axes[0].loglog(xx, frac * (xx / xm) ** (1 - f_yc["alpha"]), color=tc.C[1], ls="--", lw=1.3,
                   label=f"fit: α = {f_yc['alpha']:.2f} above {xm:.0f} staff")
    axes[0].set_xlabel("Team size (log)"); axes[0].set_ylabel("Share of companies at least this large (log)")
    axes[0].set_title("YC companies by team size", loc="left"); axes[0].legend(loc="lower left")
    ax = axes[1]
    ax.bar(range(len(by)), by.best_share * 100, color=[tc.C[0] if v else tc.GREY for v in by.best_ge_rest], width=0.8)
    ax.axhline(50, color=tc.INK, ls=":", lw=1)
    ax.set_xticks(range(len(by))); ax.set_xticklabels(by.index.str.replace("Winter ", "W").str.replace("Summer ", "S")
                                                      .str.replace("Spring ", "Sp").str.replace("Fall ", "F"), rotation=90, fontsize=7)
    for i, (nm, sh) in enumerate(zip(by.best_name, by.best_share)):
        if sh >= 0.35: ax.text(i, sh * 100 + 1, nm, rotation=90, fontsize=7, ha="center", va="bottom")
    ax.set_ylim(0, 118); ax.set_ylabel("Largest company's share of batch staff, %")
    ax.set_title("Blue = largest company ≥ rest of batch combined", loc="left")
    fig.tight_layout(); tc.save_fig(fig, "h1_fig6_yc_tail_batches")
