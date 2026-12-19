"""H7 sales vs product. Inputs are supplied by the caller."""
import numpy as np


def plot_intensity(med, plt, tc):
    sectors = ["Software and internet", "Pharma, biotech, medical", "Hardware and electronics", "Other"]
    fig, axes = plt.subplots(1, 2, figsize=(11.5, 4), sharey=True)
    present = [x for x in ["Software and internet", "Pharma, biotech, medical", "Hardware and electronics", "Other"] if x in med.index.get_level_values(0)][:2]
    for ax, sec in zip(axes, present):
        m = med.loc[sec]
        ax.plot(m.index, m.sm_int, color=tc.C[1], marker="o", ms=4, lw=2, label="Sales and marketing")
        ax.plot(m.index, m.rd_int, color=tc.C[0], marker="o", ms=4, lw=2, label="R&D")
        ax.axvline(2014.7, color=tc.GREY, lw=0.8)
        ax.set_title(f"{sec}: median % of revenue", loc="left"); ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.1), ncol=2)
    axes[0].set_ylabel("% of revenue (median firm)")
    fig.tight_layout(); tc.save_fig(fig, "h7_fig1_intensity")


def plot_efficiency(eff_y, plt, tc):
    fig, ax = plt.subplots(figsize=(8.5, 3.8))
    ax.plot(eff_y.index, eff_y["median"], color=tc.C[0], marker="o", ms=5, lw=2, label="All software and internet firms")
    ax.plot(eff_y.index, eff_y.median_rev_1bn_plus, color=tc.C[1], marker="o", ms=5, lw=2, label="Firms with $1bn+ revenue")
    ax.axhline(0, color=tc.INK, lw=0.6); ax.axvline(2014.7, color=tc.GREY, lw=0.8)
    ax.set_ylabel("New revenue per $1 of prior-year S&M (median)"); ax.legend(loc="lower left")
    ax.set_title("Sales efficiency of software and internet firms", loc="left")
    fig.tight_layout(); tc.save_fig(fig, "h7_fig2_efficiency")
    eff_y.round(2)


def plot_coefficients(gr, plt, tc, vr):
    fig, axes = plt.subplots(1, 2, figsize=(11.5, 3.8))
    lab = {"sm_int": "Sales and marketing", "rd_int": "R&D"}
    for ax, (title, tab_, samples, scale, unit) in zip(axes, [
            ("Next-year revenue growth", gr, ["all", "software and internet", "all, 2011-2014", "all, 2015+"], 0.1, "log points of growth"),
            ("Value (float / revenue)", vr[vr.x.isin(["sm_int", "rd_int"])], ["all", "software and internet"], 0.1, "log points of value")]):
        y = np.arange(len(samples))
        for i, x in enumerate(["sm_int", "rd_int"]):
            t = tab_[tab_.x == x].set_index("sample").reindex(samples)
            ax.errorbar(t.coef * scale, y + (i - 0.5) * 0.25, xerr=1.96 * t.se * scale, fmt="o", color=tc.C[1 - i], ms=6, capsize=3, label=lab[x])
        ax.axvline(0, color=tc.INK, lw=0.7); ax.set_yticks(y); ax.set_yticklabels(samples); ax.invert_yaxis()
        ax.set_xlabel(f"Effect of spending 10 more points of revenue ({unit})")
        ax.set_title(title, loc="left"); ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.22), ncol=2, fontsize=8)
    fig.tight_layout(); tc.save_fig(fig, "h7_fig3_coefficients")
