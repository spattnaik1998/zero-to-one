"""A recipe's chart specification drawn as a PNG, in the notebooks' style (thiel_common's palette).

Runs inside the sandbox. A specification is plain data:
  {"title", "xlabel", "ylabel", "xlog": bool, "categorical": bool, "hline": y, "vline": x,
   "series": [{"label", "x": [...], "y": [...], "dashed": bool, "band": [[lo...], [hi...]]}]}
"""
from __future__ import annotations

import io


def render(spec: dict) -> bytes:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    import thiel_common as tc

    tc.style()
    fig, ax = plt.subplots(figsize=(8, 4.2))
    try:
        categorical = spec.get("categorical", False)
        ticks = None
        for i, s in enumerate(spec["series"]):
            color = tc.C[i % len(tc.C)]
            pts = [(x, y) for x, y in zip(s["x"], s["y"]) if y is not None]
            if not pts:
                continue
            xs = [x for x, _ in pts]
            if categorical:
                ticks = ticks or list(dict.fromkeys(str(x) for x in s["x"]))
                xs = [ticks.index(str(x)) for x in xs]
            ax.plot(xs, [y for _, y in pts], marker="o", ms=4, lw=1.8, color=color, label=s["label"],
                    ls="--" if s.get("dashed") else "-")
            band = s.get("band")
            if band:
                keep = [(x, lo, hi) for x, lo, hi in zip(s["x"], *band) if lo is not None and hi is not None]
                if keep:
                    ax.fill_between([k[0] for k in keep], [k[1] for k in keep], [k[2] for k in keep],
                                    color=color, alpha=0.15, lw=0)
        if ticks:
            ax.set_xticks(range(len(ticks)))
            ax.set_xticklabels(ticks)
        if spec.get("xlog"):
            ax.set_xscale("log")
        if spec.get("hline") is not None:
            ax.axhline(spec["hline"], color=tc.INK, lw=0.7, ls=":")
        if spec.get("vline") is not None:
            ax.axvline(spec["vline"], color=tc.GREY, lw=0.9)
            ax.text(spec["vline"] + 0.1, ax.get_ylim()[1], " book", fontsize=8, color=tc.MUTED, va="top")
        ax.set_title(spec.get("title", ""), loc="left")
        ax.set_xlabel(spec.get("xlabel", ""))
        ax.set_ylabel(spec.get("ylabel", ""))
        if len(spec["series"]) > 1 or spec["series"][0].get("label"):
            ax.legend(loc="best", fontsize=8)
        ax.text(1.0, -0.16, "New analysis, computed on request; not part of the published analysis",
                transform=ax.transAxes, ha="right", va="top", fontsize=7.5, color=tc.MUTED)
        fig.tight_layout()
        buf = io.BytesIO()
        # no timestamp or software version in the file, so the same chart is the same bytes
        fig.savefig(buf, format="png", dpi=110, metadata={"Software": None})
        return buf.getvalue()
    finally:
        plt.close(fig)
