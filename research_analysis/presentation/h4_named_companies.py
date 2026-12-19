"""H4 named companies. Inputs are supplied by the caller."""


def plot_groups(grp, plt, spy_tr, tc):
    fig, ax = plt.subplots(figsize=(10, 5))
    for i, (g, w) in enumerate(grp.items()):
        ax.plot(w.index, w.values, color=tc.C[i], lw=2, label=f"{g} ({w.iloc[-1]:.1f}x)")
    ax.plot(spy_tr.index, spy_tr.values, color=tc.INK, lw=1.6, ls="--", label=f"S&P 500, total return ({spy_tr.iloc[-1]:.1f}x)")
    ax.set_yscale("log"); ax.axhline(1, color=tc.GREY, lw=0.8)
    ticks = [0.25, 0.5, 1, 2, 4, 8, 16]
    ax.set_yticks(ticks); ax.set_yticklabels([f"{v:g}x" for v in ticks])
    ax.set_ylabel("Value of $1 (log)"); ax.legend(loc="upper left", fontsize=8.5)
    ax.set_title("Thiel's examples since 16 Sep 2014", loc="left")
    fig.tight_layout(); tc.save_fig(fig, "h4_fig1_groups")


def plot_comparison(GROUPS, plt, score, tc):
    sc = score[score.group != "Benchmarks"].copy()
    order = list(GROUPS) + ["Later addition (from listing)"]
    sc["g"] = sc.group.map({g: i for i, g in enumerate(order)})
    sc = sc.sort_values(["g", "vs_spy"], ascending=[False, True])
    fig, ax = plt.subplots(figsize=(8.5, 6))
    cols = [tc.C[int(g)] for g in sc.g]
    ax.barh(range(len(sc)), sc.vs_spy, color=cols, height=0.7)
    ax.axvline(1, color=tc.INK, ls=":", lw=1)
    ax.set_xscale("log")
    ticks = [0.05, 0.1, 0.25, 0.5, 1, 2, 4, 8, 16]
    ax.set_xticks(ticks); ax.set_xticklabels([f"{v:g}x" for v in ticks]); ax.minorticks_off()
    ax.set_yticks(range(len(sc))); ax.set_yticklabels(sc.name, fontsize=8.5)
    xmax = max(8, sc.vs_spy.max() * 1.6); ax.set_xlim(min(0.05, sc.vs_spy.min() * 0.8), xmax * 1.9)
    for i, (v, m) in enumerate(zip(sc.vs_spy, sc.multiple)):
        ax.text(xmax * 1.1, i, f"{m:.1f}x", va="center", ha="left", fontsize=8, color=tc.INK)
    ax.text(xmax * 1.1, len(sc) - 0.3, "$1 became", va="bottom", ha="left", fontsize=8, color=tc.MUTED)
    from matplotlib.patches import Patch
    ax.legend(handles=[Patch(color=tc.C[i], label=g) for i, g in enumerate(order) if g in set(sc.group)],
              loc="upper center", bbox_to_anchor=(0.45, -0.12), ncol=2, fontsize=8)
    ax.set_xlabel("Multiple relative to the S&P 500 over the same window (log; 1 = matched the index)")
    ax.set_title("Beat or trailed the index? (label: absolute multiple)", loc="left")
    fig.tight_layout(); tc.save_fig(fig, "h4_fig2_vs_spy")


def plot_pairs(DEALS, NAMES, W, plt, spy_tr, tc):
    fig, axes = plt.subplots(1, 2, figsize=(11, 4))
    for ax, pair in zip(axes, [("TWTR", "NYT"), ("GOOGL", "AIRLINES")]):
        for i, t in enumerate(pair):
            if t in W:
                w = W[t].dropna(); ax.plot(w.index, w.values, color=tc.C[i], lw=2, label=f"{NAMES[t]} ({w.iloc[-1]:.2f}x)")
        ax.plot(spy_tr.index, spy_tr.values, color=tc.INK, lw=1.2, ls="--", label="S&P 500")
        if pair[0] in DEALS: ax.axvline(DEALS[pair[0]][0], color=tc.GREY, lw=0.8); ax.text(DEALS[pair[0]][0], ax.get_ylim()[1], " taken private", fontsize=8, va="top", color=tc.MUTED)
        ax.set_yscale("log"); ax.legend(loc="upper left", fontsize=8.5); ax.set_ylabel("Value of $1 (log)")
        from matplotlib.ticker import FuncFormatter, NullFormatter
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}x")); ax.yaxis.set_minor_formatter(NullFormatter())
    axes[0].set_title("Twitter vs the New York Times", loc="left"); axes[1].set_title("Google vs US airlines", loc="left")
    fig.tight_layout(); tc.save_fig(fig, "h4_fig3_pairs")
