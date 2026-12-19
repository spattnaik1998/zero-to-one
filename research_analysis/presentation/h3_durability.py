"""H3 durability. Inputs are supplied by the caller."""
import numpy as np


def plot_persistence(pers, plt, rev, tc):
    fig, axes = plt.subplots(1, 2, figsize=(11, 4))
    for i, (per, g) in enumerate(pers.groupby("period")):
        m = g.groupby("k")[["still_top_decile", "below_median", "gone"]].mean() * 100
        axes[0].plot(m.index, m.still_top_decile, "o-", color=tc.C[i], ms=5, label=f"Still top decile ({per})")
        axes[0].plot(m.index, m.gone, "o--", color=tc.C[i], ms=4, lw=1.2, alpha=0.7, label=f"No longer filing ({per})")
    axes[0].set_xlabel("Years later"); axes[0].set_ylabel("% of top-decile ROA firms"); axes[0].set_ylim(0, 100)
    axes[0].set_title("Top-decile ROA firms, k years later", loc="left"); axes[0].legend(loc="upper right", fontsize=8)
    for i, (per, g) in enumerate(rev.groupby("period")):
        axes[1].errorbar(g.k, g.slope, yerr=1.96 * g.se, fmt="o-", color=tc.C[i], ms=5, capsize=2, label=per)
    axes[1].axhline(0, color=tc.INK, lw=0.6)
    axes[1].set_xlabel("Years later"); axes[1].set_ylabel("Slope of ROA gap at t+k on gap at t")
    axes[1].set_title("How much of a profitability gap survives", loc="left"); axes[1].legend(loc="upper right")
    fig.tight_layout(); tc.save_fig(fig, "h3_fig1_roa_persistence")


def plot_leadership(H, by, plt, tc):
    fig, ax = plt.subplots(figsize=(8.5, 4))
    cols = {"still leader": tc.C[0], "lost lead": tc.C[3], "gone": tc.GREY}
    bottom = np.zeros(len(by))
    for s_ in ["still leader", "lost lead", "gone"]:
        ax.bar(by.index, by[s_], bottom=bottom, color=cols[s_], label=s_, width=0.75, edgecolor="white", linewidth=1)
        bottom += by[s_].values
    for x, n in by.n.items(): ax.text(x, 101, str(n), ha="center", fontsize=7.5, color=tc.MUTED)
    ax.set_ylim(0, 108); ax.set_ylabel("% of industry leaders"); ax.set_xlabel(f"Base year (leaders counted above bars); outcome {H} years later")
    ax.set_xticks(by.index); ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.2), ncol=3)
    ax.set_title("Industry leaders five years later", loc="left")
    fig.tight_layout(); tc.save_fig(fig, "h3_fig2_leader_persistence")


def plot_survival(END, entrants, plt, t20, tc):
    fig, ax = plt.subplots(figsize=(9, 7))
    fell = []
    for _, r in t20.iterrows():
        r1 = r[f"rank_{END}"]
        col = tc.C[0] if r.still_top20 else tc.GREY
        ax.text(-0.04, r.rank_2014, r.firm.title()[:30], ha="right", va="center", fontsize=8)
        if r1 == r1 and r1 <= 40:
            ax.plot([0, 1], [r.rank_2014, r1], color=col, lw=1.6, marker="o", ms=5)
            ax.text(1.04, r1, f"{int(r1)}", ha="left", va="center", fontsize=8, color=tc.MUTED)
        else:
            ax.plot([0, 0.25], [r.rank_2014, r.rank_2014 + 3], color=col, lw=1.2, ls=":")
            fell.append(f"{r.firm.title()[:22]} ({'not filing' if r1 != r1 else int(r1)})")
    ax.axhline(20.5, color=tc.INK, ls=":", lw=0.8)
    ax.text(1.3, 1, f"New to the top 20 in {END}:\n" + "\n".join(entrants), va="top", fontsize=8, color=tc.INK)
    if fell:
        ax.text(1.3, 25, f"Fell below rank 40:\n" + "\n".join(fell), va="top", fontsize=8, color=tc.MUTED)
    ax.set_xlim(-0.95, 2.0); ax.set_ylim(41, 0); ax.set_xticks([0, 1]); ax.set_xticklabels(["2014", str(END)])
    ax.set_yticks([]); ax.grid(False)
    for sp in ["left", "bottom"]: ax.spines[sp].set_visible(False)
    ax.set_title(f"The 20 largest US firms of 2014: rank by public float in {END}\n(blue = still top 20; dotted line = rank 20)", loc="left")
    fig.tight_layout(); tc.save_fig(fig, "h3_fig3_top20")


def plot_payback(pb, plt, tc):
    top = pb.head(30).iloc[::-1]
    fig, ax = plt.subplots(figsize=(8.5, 8))
    ax.barh(range(len(top)), top.pv_payback * 100, color=[tc.C[0] if t else tc.GREY for t in top.tech], height=0.7)
    ax.axvline(100, color=tc.INK, ls=":", lw=1)
    ax.set_yticks(range(len(top))); ax.set_yticklabels([f.title()[:30] for f in top.firm], fontsize=8)
    ax.set_xlabel("Present value of 2015–2025 free cash flow, % of 2014 public float (8% discount rate)")
    ax.text(101, len(top) - 0.5, "2014 price fully repaid", fontsize=8, va="top")
    ax.set_title("How much of the 2014 price did the next 11 years repay? (blue = tech)", loc="left")
    fig.tight_layout(); tc.save_fig(fig, "h3_fig4_payback")
