"""H5 indefinite optimism. Inputs are supplied by the caller."""
import numpy as np


def plot_eras(plt, t15, t9, tc):
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.2), gridspec_kw={"width_ratios": [1.3, 1]})
    ax = axes[0]
    ax.axvspan(1998.5, 2000.5, color=tc.GREY, alpha=0.15); ax.text(1999.5, 96, "dot-com", ha="center", fontsize=8, color=tc.MUTED)
    ax.axvline(2014.7, color=tc.GREY, lw=0.9); ax.text(2014.8, 96, " book", fontsize=8, color=tc.MUTED)
    ax.plot(t9.year, t9.pct_eps_negative, color=tc.C[0], marker="o", ms=4, lw=1.8)
    for y in (2000, 2014, 2018, 2021, 2025):
        v = t9.set_index("year").pct_eps_negative[y]; ax.annotate(f"{v:.0f}%", (y, v), xytext=(0, 9), textcoords="offset points", ha="center", fontsize=8,
                                                    bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none"))
    ax.set_ylim(0, 100); ax.set_ylabel("% of IPOs with negative earnings")
    ax.set_title("US IPOs losing money before listing, 1980–2025", loc="left")
    ax = axes[1]
    yrs = t15.year
    ax.bar(yrs - 0.2, t9.set_index("year").n_ipos.reindex(yrs).values, width=0.4, color=tc.C[0], label="Operating-company IPOs")
    ax.bar(yrs + 0.2, t15.n_spacs, width=0.4, color=tc.C[1], label="SPAC IPOs")
    ax.set_ylabel("Number of IPOs"); ax.legend(loc="upper left")
    ax.set_title("The SPAC wave, 2003–2025", loc="left")
    fig.text(0.01, -0.02, "Source: Jay R. Ritter, IPO Statistics, Tables 9 and 15b.", fontsize=8, color=tc.MUTED)
    fig.tight_layout(); tc.save_fig(fig, "h5_fig1_unprofitable_ipos")


def plot_returns(plt, t16, tc):
    print(t16.to_string(index=False))
    fig, ax = plt.subplots(figsize=(8.5, 3.8))
    grp = t16[t16.profitability != "All"].copy()
    grp["label"] = grp.sales_group.replace({"All": "All IPOs"})
    cats = ["All IPOs", "Sales < $100m", "Sales > $100m"]
    x = np.arange(len(cats))
    for i, prof in enumerate(["Unprofitable", "Profitable"]):
        v = grp[grp.profitability == prof].set_index("label").bhr3_style_adj_pct.reindex(cats)
        ax.bar(x + (i - 0.5) * 0.38, v, width=0.36, color=tc.C[1] if prof == "Unprofitable" else tc.C[0], label=prof)
        for xi, vi in zip(x, v): ax.text(xi + (i - 0.5) * 0.38, vi + (1 if vi >= 0 else -1), f"{vi:+.1f}%", ha="center", va="bottom" if vi >= 0 else "top", fontsize=8)
    ax.axhline(0, color=tc.INK, lw=0.7); ax.set_xticks(x); ax.set_xticklabels(cats)
    ax.set_ylabel("3-year return vs matched firms, %"); ax.legend(loc="lower right")
    ax.set_title("Style-adjusted 3-year returns after IPO, 1980–2024 (Ritter Table 16b)", loc="left")
    fig.tight_layout(); tc.save_fig(fig, "h5_fig2_ritter_returns")


def plot_cohorts(by_year, out_all, plt, tc):
    fig, axes = plt.subplots(1, 2, figsize=(11, 4))
    ax = axes[0]
    ax.plot(by_year.index, by_year.pct_loss, "o-", color=tc.C[0], ms=5, label="New SEC filers (this notebook)")
    ax.plot(by_year.index, by_year.ritter_pct, "o--", color=tc.C[1], ms=5, label="IPOs (Ritter)")
    ax.set_ylim(0, 100); ax.set_ylabel("% losing money on arrival"); ax.legend(loc="lower left")
    ax.set_title("Loss-making share of new public companies", loc="left")
    ax = axes[1]
    labels = ["Survived 3 years", "Survivors worth more\nafter 3 years", "Profitable after\n3 years"]
    cols = ["survived_3y_pct", "share_survivors_up_pct", "profitable_after_3y_pct"]
    x = np.arange(len(cols))
    for i, g in enumerate(["Losing money", "Profitable"]):
        v = out_all.loc[g, cols].values
        ax.bar(x + (i - 0.5) * 0.38, v, width=0.36, color=tc.C[1] if g == "Losing money" else tc.C[0], label=f"{g} on arrival")
        for xi, vi in zip(x, v): ax.text(xi + (i - 0.5) * 0.38, vi + 1.5, f"{vi:.0f}%", ha="center", fontsize=8)
    ax.set_xticks(x); ax.set_xticklabels(labels); ax.set_ylim(0, 105); ax.set_ylabel("% of cohort")
    ax.legend(loc="upper right"); ax.set_title("Three years later (cohorts 2013–2022)", loc="left")
    fig.tight_layout(); tc.save_fig(fig, "h5_fig3_sec_cohorts")


def plot_energy(CLEAN, ct, plt, px, solar, tc):
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.3), gridspec_kw={"width_ratios": [1, 1.1]})
    ax = axes[0]
    y0 = 2014
    sol = solar.loc[y0:] / solar[y0]
    ax.plot(sol.index, sol.values, color=tc.C[2], lw=2.4, marker="o", ms=4, label=f"World solar generation ({sol.iloc[-1]:.0f}x)")
    for i, t in enumerate(["TAN", "ICLN", "SPY"]):
        a = px[t].resample("YE").last(); a.index = a.index.year
        a = a.loc[y0:] / px[t].loc[:"2014-12-31"].iloc[-1]
        col = tc.INK if t == "SPY" else tc.C[[0, 1][i]]
        ax.plot(a.index, a.values, color=col, lw=1.8, ls="--" if t == "SPY" else "-", label=f"{CLEAN[t]} ({a.iloc[-1]:.1f}x)")
    ax.set_yscale("log"); ax.axhline(1, color=tc.GREY, lw=0.8)
    from matplotlib.ticker import FuncFormatter, NullFormatter
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}x")); ax.yaxis.set_minor_formatter(NullFormatter())
    ax.set_ylabel("Index, end of 2014 = 1 (log)"); ax.legend(loc="upper left", fontsize=8)
    ax.set_title("Solar output vs solar investors since 2014", loc="left")
    ax = axes[1]
    d = ct[(ct.window == "since book (16 Sep 2014)") & ~ct.ticker.isin(["SPY", "QQQ"])].sort_values("vs_spy")
    ax.barh(range(len(d)), d.vs_spy, color=[tc.C[0] if t in ("PBW", "ICLN", "TAN", "QCLN") else tc.C[1] for t in d.ticker], height=0.7)
    ax.axvline(1, color=tc.INK, ls=":", lw=1); ax.set_xscale("log")
    ax.set_yticks(range(len(d))); ax.set_yticklabels([f"{n} ({t})" for t, n in zip(d.ticker, d.name)], fontsize=8)
    xmax = max(4, d.vs_spy.max() * 1.5); ax.set_xlim(min(0.02, d.vs_spy.min() * 0.7), xmax * 2)
    for i, m in enumerate(d.multiple): ax.text(xmax * 1.1, i, f"{m:.2f}x", va="center", fontsize=8)
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}x"))
    ax.set_xlabel("Multiple relative to the S&P 500 since 16 Sep 2014 (log); right: $1 became")
    from matplotlib.patches import Patch
    ax.legend(handles=[Patch(color=tc.C[0], label="ETF"), Patch(color=tc.C[1], label="Company")], loc="upper center",
              bbox_to_anchor=(0.45, -0.16), ncol=2, fontsize=8)
    ax.set_title("Clean-energy stocks against the index", loc="left")
    fig.tight_layout(); tc.save_fig(fig, "h5_fig4_cleantech")
