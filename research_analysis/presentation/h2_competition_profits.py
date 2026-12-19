"""H2 competition profits. Inputs are supplied by the caller."""
import numpy as np
import pandas as pd


def plot_census(fd, plt, tc, xs):
    fig, axes = plt.subplots(1, 2, figsize=(11, 4))
    for i, (y, g) in enumerate(xs.dropna(subset=["log_hhi", "pcm"]).groupby("census_year")):
        b = g.assign(bin=pd.qcut(g.log_hhi, 20, labels=False, duplicates="drop")).groupby("bin")[["hhi", "pcm"]].mean()
        axes[0].plot(b.hhi, b.pcm * 100, "o", color=tc.C[i], ms=7, label=f"{y} ({len(g)} industries)")
    axes[0].set_xscale("log")
    from matplotlib.ticker import FuncFormatter
    axes[0].xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:,.0f}")); axes[0].xaxis.set_minor_formatter(FuncFormatter(lambda v, _: ""))
    axes[0].set_xlabel("HHI, 50 largest firms (log)"); axes[0].set_ylabel("Price-cost margin, %")
    axes[0].set_title("Price-cost margin by HHI bin (20 bins)", loc="left"); axes[0].legend(loc="upper left")
    ax = axes[1]
    b = fd.assign(bin=pd.qcut(fd.d_cr4, 15, labels=False, duplicates="drop")).groupby("bin")[["d_cr4", "d_pcm"]].mean()
    ax.scatter(fd.d_cr4, fd.d_pcm * 100, s=8, color=tc.GREY, alpha=0.4)
    ax.plot(b.d_cr4, b.d_pcm * 100, "o-", color=tc.C[0], ms=6, lw=1.2, label="Binned means")
    ax.axhline(0, color=tc.INK, lw=0.6); ax.axvline(0, color=tc.INK, lw=0.6)
    ax.set_xlim(fd.d_cr4.quantile(0.01), fd.d_cr4.quantile(0.99)); ax.set_ylim(np.nanpercentile(fd.d_pcm * 100, [1, 99]))
    ax.set_xlabel("Change in CR4, 2017 to 2022 (points)"); ax.set_ylabel("Change in price-cost margin (points)")
    ax.set_title("Within-industry changes", loc="left"); ax.legend(loc="upper left")
    fig.tight_layout(); tc.save_fig(fig, "h2_fig1_census_margins")


def plot_margins(fin, plt, tc):
    labels = list(fin.share_bin.cat.categories)
    fig, ax = plt.subplots(figsize=(8.5, 4.2))
    for i, (lab, g) in enumerate([("2011-2014", fin[fin.year <= 2014]), ("2015-2025", fin[fin.year >= 2015])]):
        s = g.groupby("share_bin", observed=True).margin_dm.median() * 100
        n = g.groupby("share_bin", observed=True).size()
        ax.plot(range(len(s)), s.values, "o-", color=tc.C[i], ms=6, label=f"{lab} ({len(g):,} firm-years)")
    ax.axhline(0, color=tc.INK, lw=0.6)
    ax.set_xticks(range(len(labels))); ax.set_xticklabels(labels)
    ax.set_xlabel("Revenue share of the firm's 4-digit SIC industry (public filers)")
    ax.set_ylabel("Operating margin minus industry-year mean, pts (median)")
    ax.set_title("Operating margin by market-share band", loc="left"); ax.legend(loc="upper left")
    fig.tight_layout(); tc.save_fig(fig, "h2_fig2_share_margin")


def plot_airlines(cmpm, plt, tc):
    fig, ax = plt.subplots(figsize=(9, 4.2))
    ax.plot(cmpm.index, cmpm.bigtech_op_margin_pct, color=tc.C[0], marker="o", ms=5, lw=2, label="Big tech (5 firms, aggregate)")
    ax.plot(cmpm.index, cmpm.airlines_op_margin_pct, color=tc.C[1], marker="o", ms=5, lw=2, label="US scheduled airlines (SIC 4512, aggregate)")
    ax.axhline(0, color=tc.INK, lw=0.6); ax.axvline(2014.7, color=tc.GREY, lw=0.9)
    ax.text(2014.8, ax.get_ylim()[1], " book", fontsize=8, color=tc.MUTED, va="top")
    ax.set_ylabel("Operating margin, %"); ax.set_title("Thiel's airline-versus-Google comparison, extended to 2025", loc="left")
    ax.legend(loc="lower left"); fig.tight_layout(); tc.save_fig(fig, "h2_fig3_airlines_bigtech")
