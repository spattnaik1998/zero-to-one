"""H6 stagnation. Inputs are supplied by the caller."""
import numpy as np


def plot_productivity(g_lp, g_tfp, plt, tc):
    fig, ax = plt.subplots(figsize=(9, 4.2))
    periods = g_lp.period.tolist()
    x = np.arange(len(periods))
    for i, (lab, g) in enumerate([("Labour productivity", g_lp), ("Total factor productivity", g_tfp)]):
        g = g.reset_index(drop=True)
        for k, row in g.iterrows():                               # rows are in the same period order for both measures
            xi = x[k] + (i - 0.5) * 0.38
            ax.bar(xi, row.growth_pct_per_year, width=0.36, color=tc.C[i], label=lab if k == 0 else None)
            note = "" if row.period == periods[k] else f"\n({row.period})"
            ax.text(xi, row.growth_pct_per_year + 0.05, f"{row.growth_pct_per_year:.1f}%{note}", ha="center", va="bottom", fontsize=7.5)
    ax.set_xticks(x); ax.set_xticklabels(periods); ax.axhline(0, color=tc.INK, lw=0.6)
    ax.set_ylabel("Average growth, % per year"); ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.1), ncol=2)
    ax.set_ylim(min(0, ax.get_ylim()[0]), ax.get_ylim()[1] * 1.25)
    ax.set_title("US productivity growth by period (the last period starts in the book's year)", loc="left")
    fig.tight_layout(); tc.save_fig(fig, "h6_fig1_productivity")


def plot_prices(END, ITEMS, plt, rel, tc):
    from matplotlib.ticker import FuncFormatter, NullFormatter
    BASE = 2000
    fig, ax = plt.subplots(figsize=(9.5, 5.5))
    ends = []
    for sid, r in rel.items():
        lab, grp = ITEMS[sid]
        b = BASE if BASE in r.index else int(r.index.min())
        rr = 100 * r.loc[b:] / r[b]
        col = tc.C[0] if grp == "bits" else tc.C[1]
        ax.plot(rr.index, rr.values, color=col, lw=1.6, alpha=0.9)
        ends.append([rr.values[-1], lab + ("" if b == BASE else f" (from {b})"), col])
    ends.sort(key=lambda e: e[0])
    ypos = []
    for v, lab, col in ends:                                   # spread end labels so they do not collide (log space)
        y = np.log10(v)
        if ypos and y - ypos[-1] < 0.055: y = ypos[-1] + 0.055
        ypos.append(y)
        ax.text(END + 0.4, 10 ** y, lab, va="center", fontsize=7.8, color=tc.INK)
    lo = min(e[0] for e in ends); allv = np.concatenate([100 * (r.loc[(BASE if BASE in r.index else int(r.index.min())):] /
           r[BASE if BASE in r.index else int(r.index.min())]).values for r in rel.values()])
    ax.set_ylim(min(allv.min(), lo) * 0.8, max(allv.max(), 10 ** (max(ypos) + 0.04)) * 1.12)   # explicit: log axes must stay > 0
    ax.set_xticks(range(BASE, END + 1, 5))
    ax.set_yscale("log"); ax.axhline(100, color=tc.GREY, lw=0.8)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}")); ax.yaxis.set_minor_formatter(NullFormatter())
    ax.axvline(2014.7, color=tc.GREY, lw=0.8); ax.text(2014.8, ax.get_ylim()[1], " book", fontsize=8, va="top", color=tc.MUTED)
    ax.set_xlim(BASE - 0.5, END + 9)
    ax.set_ylabel(f"Price relative to all-items CPI, {BASE} = 100 (log)")
    ax.plot([], [], color=tc.C[0], label="Bits"); ax.plot([], [], color=tc.C[1], label="Atoms"); ax.legend(loc="lower left")
    ax.set_title("What got cheaper and what got dearer, relative to the CPI", loc="left")
    fig.tight_layout(); tc.save_fig(fig, "h6_fig2_bits_atoms")


def plot_investment(plt, shares, tc):
    fig, ax = plt.subplots(figsize=(9, 4))
    for i, c in enumerate(shares.columns):
        ax.plot(shares.index, shares[c], color=tc.C[i], lw=2)
        last_vals = shares.iloc[-1].sort_values()
        yv = shares[c].iloc[-1] + (1.6 if c == last_vals.index[-1] and last_vals.iloc[-1] - last_vals.iloc[-2] < 3 else
                                   -1.6 if c == last_vals.index[-2] and last_vals.iloc[-1] - last_vals.iloc[-2] < 3 else 0)
        ax.text(shares.index[-1] + 0.6, yv, f"{c} {shares[c].iloc[-1]:.0f}%", va="center", fontsize=8.5)
    ax.axvline(2014.7, color=tc.GREY, lw=0.8); ax.set_xlim(shares.index.min(), shares.index.max() + 16)
    ax.set_xticks([y for y in range(1950, int(shares.index.max()) + 1, 10)])
    ax.set_ylabel("% of private nonresidential fixed investment")
    ax.set_title("From buildings and machines to software and R&D", loc="left")
    fig.tight_layout(); tc.save_fig(fig, "h6_fig3_investment")


def plot_longevity(dec, le, plt, tc):
    fig, ax = plt.subplots(figsize=(9, 3.8))
    ax.plot(le.index, le.values, color=tc.C[2], lw=2, marker="o", ms=3)
    for y, off in [(1960, 7), (1970, 7), (1990, 7), (2014, 7), (2019, 7), (2021, -14), (int(le.index.max()), 7)]:
        if y in le.index: ax.annotate(f"{le[y]:.1f}", (y, le[y]), xytext=(0, off), textcoords="offset points", ha="center", fontsize=8)
    ax.axvline(2014.7, color=tc.GREY, lw=0.8)
    ax.set_ylabel("Years"); ax.set_title("US life expectancy at birth (World Bank)", loc="left")
    fig.tight_layout(); tc.save_fig(fig, "h6_fig4_life_expectancy")
    dec.round(2)
