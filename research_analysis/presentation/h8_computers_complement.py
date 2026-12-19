"""H8 computers complement. Inputs are supplied by the caller."""
import numpy as np
import pandas as pd


def plot_aggregate(LAST, earn, epop, plt, prod, tc, unemp):
    fig, axes = plt.subplots(1, 2, figsize=(11.5, 4))
    ax = axes[0]
    for s, lab, c in [(prod, "Output per hour (nonfarm business)", tc.C[0]), (earn, "Real median weekly earnings", tc.C[1])]:
        s = s.loc[1979:LAST]; ax.plot(s.index, 100 * s / s.iloc[0], color=c, lw=2, label=lab)
    ax.axvline(2014.7, color=tc.GREY, lw=0.8); ax.text(2015.2, ax.get_ylim()[0] + 5, "book", color=tc.MUTED, fontsize=8)
    ax.set_ylabel("Index, 1979 = 100"); ax.set_title("Productivity and pay", loc="left"); ax.legend(loc="upper left")
    ax = axes[1]
    e = epop.loc[1979:LAST]; u = unemp.loc[1979:LAST]
    ax.plot(e.index, e, color=tc.C[2], lw=2, label="Employment rate, ages 25-54 (left)")
    ax.set_ylabel("% of population aged 25-54"); ax.set_ylim(e.min() - 1, e.max() + 1.5)
    ax2 = ax.twinx(); ax2.plot(u.index, u, color=tc.C[3], lw=1.6, ls="--", label="Unemployment rate (right)")
    ax2.set_ylabel("% of labour force"); ax2.set_ylim(0, 12); ax2.grid(False)
    ax.axvline(2014.7, color=tc.GREY, lw=0.8)
    h1, l1 = ax.get_legend_handles_labels(); h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, loc="upper center", bbox_to_anchor=(0.5, -0.08), ncol=2, fontsize=8); ax.set_title("Jobs", loc="left")
    fig.tight_layout(); tc.save_fig(fig, "h8_fig1_aggregate")


def plot_quintiles(END, plt, q_auto, q_comp, q_rep, tc):
    fig, axes = plt.subplots(1, 2, figsize=(11.5, 4))
    x = np.arange(5); wdt = 0.27
    for ax, col, ttl in [(axes[0], "emp_growth_pct_yr", f"Employment growth, 2014-{END}"), (axes[1], "real_wage_growth_pct_yr", f"Real wage growth, 2014-{END}")]:
        for i, (t, lab) in enumerate([(q_comp, "Computer use"), (q_auto, "Degree of automation"), (q_rep, "Repetitiveness")]):
            ax.bar(x + (i - 1) * wdt, t[col].values, wdt, color=tc.C[i], label=lab)
        ax.axhline(0, color=tc.INK, lw=0.7); ax.set_xticks(x); ax.set_xticklabels(["Q1\nleast", "Q2", "Q3", "Q4", "Q5\nmost"])
        ax.set_ylabel("% per year"); ax.set_title(ttl, loc="left")
    axes[0].legend(loc="upper left", fontsize=8)
    fig.text(0.5, -0.02, "Occupations split into fifths of 2014 employment by each O*NET trait", ha="center", color=tc.MUTED, fontsize=8)
    fig.tight_layout(); tc.save_fig(fig, "h8_fig2_quintiles")


def plot_growth(END, plt, reg, tc):
    d = reg[reg.emp_2014 >= 20_000]
    fig, ax = plt.subplots(figsize=(8.5, 5))
    ax.scatter(d.computer, d.g_emp.clip(-12, 12), s=np.sqrt(d.emp_2014) / 6, color=tc.C[0], alpha=0.35, lw=0)
    b = np.polyfit(d.computer, d.g_emp, 1, w=np.sqrt(d.emp_2014)); xs = np.linspace(d.computer.min(), d.computer.max(), 50)
    ax.plot(xs, np.polyval(b, xs), color=tc.C[1], lw=2, label=f"Employment-weighted fit (slope {b[0]:.2f} pts per O*NET point)")
    lab = pd.concat([d.nlargest(4, "emp_2014"), d[d.emp_2014 > 300_000].nsmallest(3, "g_emp"), d[d.emp_2014 > 300_000].nlargest(3, "g_emp")]).drop_duplicates()
    placed = []
    for _, r in lab.sort_values("g_emp", ascending=False).iterrows():
        x0, y0 = r.computer, float(np.clip(r.g_emp, -12, 12)); ty = y0 + 0.6
        while any(abs(ty - py) < 0.75 and abs(x0 - px) < 1.6 for px, py in placed):
            ty -= 0.8
        placed.append((x0, ty))
        right = x0 > 3.6
        ax.annotate(r.title.replace(" (and related)", "")[:44], (x0, y0), xytext=(x0 + (-0.08 if right else 0.08), ty),
                    fontsize=7, color=tc.INK, ha="right" if right else "left", va="center",
                    arrowprops=dict(arrowstyle="-", color=tc.MUTED, lw=0.5))
    ax.axhline(0, color=tc.INK, lw=0.7); ax.set_ylim(-12.5, 12.5)
    ax.set_xlabel("Importance of working with computers (O*NET, 1-5)"); ax.set_ylabel(f"Employment growth 2014-{END}, % per year")
    ax.set_title("Occupations with 20,000+ workers in 2014 (bubble size = 2014 employment)", loc="left"); ax.legend(loc="lower right", fontsize=8)
    tc.save_fig(fig, "h8_fig3_scatter")


def plot_exposure(AI, END, plt, q_post, q_pre, tc):
    if AI:
        fig, axes = plt.subplots(1, 2, figsize=(11.5, 4))
        x = np.arange(5)
        for ax, col, ttl in [(axes[0], "emp_growth_pct_yr", "Employment growth"), (axes[1], "real_wage_growth_pct_yr", "Real wage growth")]:
            ax.bar(x - 0.2, q_pre[col].values, 0.4, color=tc.GREY, label="2014-2022")
            ax.bar(x + 0.2, q_post[col].values, 0.4, color=tc.C[0], label=f"2022-{END}")
            ax.axhline(0, color=tc.INK, lw=0.7); ax.set_xticks(x); ax.set_xticklabels(["Q1\nleast", "Q2", "Q3", "Q4", "Q5\nmost"])
            ax.set_ylabel("% per year"); ax.set_title(f"{ttl} by AI exposure", loc="left")
        axes[0].legend(loc="upper left", fontsize=8)
        fig.text(0.5, -0.02, "Fifths of base-year employment by AI Occupational Exposure (Felten, Raj and Seamans 2021)", ha="center", color=tc.MUTED, fontsize=8)
        fig.tight_layout(); tc.save_fig(fig, "h8_fig4_ai")
