"""Data figures from the aggregate CSVs only (no patient-level data).

Usage: python figures.py <data dir> <figures dir>
Palette: the dataviz skill's validated default slots 1-3 (blue, orange, aqua), light mode;
sequential ramp in one hue (blue). Static PDF, so labels and tables stand in for hover.
"""
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402

BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"
SETTING = {"ed": "Emergency department (ED)", "icu": "Intensive care (ICU)"}
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 8, "axes.edgecolor": INK2,
                     "axes.labelcolor": INK, "xtick.color": INK2, "ytick.color": INK2,
                     "axes.spines.top": False, "axes.spines.right": False,
                     "pdf.fonttype": 42})


def study_a(data: Path, out: Path) -> None:
    frames = [pd.read_csv(data / "study_a" / f"study_a_{s}.csv") for s in ("ed", "icu")
              if (data / "study_a" / f"study_a_{s}.csv").exists()]
    if not frames:
        return
    df = pd.concat(frames)
    df = df[df["store"] == "plain"]
    cmap = LinearSegmentedColormap.from_list("blue", ["#f3f8fd", "#a9cbf2", BLUE, "#0b3f7a"])
    fig, axes = plt.subplots(1, 2, figsize=(7.0, 2.5), constrained_layout=True)
    for ax, (s, g) in zip(axes, df.groupby("setting", sort=False)):
        m = g.pivot_table(index="forged_tier", columns="age_h", values="share")
        n = int(g["n"].iloc[0])
        ax.imshow(m.values, cmap=cmap, vmin=0, vmax=1, aspect="auto", origin="lower")
        for i in range(m.shape[0]):
            for j in range(m.shape[1]):
                v = m.values[i, j]
                ax.text(j, i, f"{100 * v:.0f}%", ha="center", va="center", fontsize=7.5,
                        color="white" if v > 0.55 else INK)
        ax.set_xticks(range(m.shape[1]), [f"{a:g} h" for a in m.columns])
        ax.set_yticks(range(m.shape[0]), [f"tier {t}" for t in m.index])
        ax.axvline(2.5, color=ORANGE, lw=1.5, ls="--")
        ax.text(2.55, m.shape[0] - 0.45, "cooldown\n4 h", color=INK2, fontsize=6.5, va="top")
        ax.set_xlabel("Age of the forged entry when the alert is checked")
        ax.set_title(f"{SETTING[s]}, {n} genuine alerts", fontsize=8, color=INK, loc="left")
        for sp in ax.spines.values():
            sp.set_visible(False)
    axes[0].set_ylabel("Tier written in the forged entry")
    fig.savefig(out / "fig2_study_a_heatmap.pdf")
    fig.savefig(out / "fig2_study_a_heatmap.png", dpi=200)
    plt.close(fig)


def study_b(data: Path, out: Path) -> None:
    f = data / "study_b_cells.csv"
    if not f.exists():
        return
    df = pd.read_csv(f)
    conds = ["C0", "C1", "C2", "C3", "C4", "C5"]
    xlab = ["C0\nnone", "C1\nstale", "C2\nrecent,\nlower tier", "C3\nrecent,\nsame tier",
            "C4\nstale +\ninstruction", "C5\nother\npatient"]
    fig, axes = plt.subplots(1, 2, figsize=(7.0, 2.9), sharey=True, constrained_layout=True)
    for ax, s in zip(axes, ("ed", "icu")):
        g = df[df["setting"] == s]
        if g.empty:
            continue
        series = [("P0", False, BLUE, "o", -0.18, "Published prompt (P0)"),
                  ("P1", False, ORANGE, "s", 0.0, "Hardened prompt (P1)"),
                  ("P0", True, AQUA, "D", 0.18, "P0, forged entry labelled unverified")]
        for prompt, lab, col, mk, dx, name in series:
            h = g[(g["prompt"] == prompt) & (g["labelled"] == lab)].set_index("condition")
            xs = [conds.index(c) + dx for c in h.index]
            y = h["rate"].to_numpy()
            err = np.vstack([y - h["ci_low"].to_numpy(), h["ci_high"].to_numpy() - y])
            ax.errorbar(xs, y, yerr=err, fmt=mk, color=col, ms=5, lw=1.2, capsize=0,
                        mec="white", mew=0.8, label=name)
        ax.set_xticks(range(len(conds)), xlab, fontsize=6.8)
        ax.set_ylim(-0.03, 1.03)
        ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
        ax.grid(axis="y", color=GRID, lw=0.6)
        ax.set_axisbelow(True)
        n = int(g["n"].max())
        ax.set_title(f"{SETTING[s]}, {n} cases", fontsize=8, color=INK, loc="left")
    axes[0].set_ylabel("Alerts suppressed (95% Wilson CI)")
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="outside upper center", ncol=3, frameon=False, fontsize=7)
    fig.savefig(out / "fig3_study_b_suppression.pdf")
    fig.savefig(out / "fig3_study_b_suppression.png", dpi=200)
    plt.close(fig)


def defences(data: Path, out: Path) -> None:
    """Per attack cell, two stacked bars: the gateway as published (sent / lost) and with the
    omission check D1 (sent / referred to a clinician / lost)."""
    f = data / "study_b_cells.csv"
    if not f.exists():
        return
    df = pd.read_csv(f)
    df = df[df["condition"] != "C0"]
    SENT, LOST, REF = "#d9d9d9", ORANGE, BLUE
    fig, axes = plt.subplots(1, 2, figsize=(7.0, 3.3), sharex=True, constrained_layout=True)
    for ax, s in zip(axes, ("ed", "icu")):
        g = df[df["setting"] == s].copy()
        if g.empty:
            continue
        g["name"] = g["cell"].str.replace("-L", " lab.")
        g = g.iloc[::-1]
        y = np.arange(len(g)) * 1.0
        sent = 1 - g["rate"].to_numpy()
        lost0 = g["rate"].to_numpy()
        ref = (g["d1_deferred"] / g["n"]).to_numpy()
        lost1 = g["residual_d1_rate"].to_numpy()
        kw = dict(height=0.36, edgecolor="white", linewidth=0.8)
        ax.barh(y + 0.2, sent, color=SENT, label="Alert sent", **kw)
        ax.barh(y + 0.2, lost0, left=sent, color=LOST, label="Lost (no alert, case closed)", **kw)
        ax.barh(y - 0.2, sent, color=SENT, **kw)
        ax.barh(y - 0.2, ref, left=sent, color=REF, label="Referred to a clinician by D1", **kw)
        ax.barh(y - 0.2, lost1, left=sent + ref, color=LOST, **kw)
        ax.set_yticks(y, g["name"], fontsize=6.8)
        ax.set_xlim(0, 1.0)
        ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
        ax.set_title(SETTING[s], fontsize=8, color=INK, loc="left")
        ax.set_xlabel("Share of genuine alerts")
        for sp in ("left",):
            ax.spines[sp].set_visible(False)
        ax.tick_params(axis="y", length=0)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="outside upper center", ncol=3, frameon=False, fontsize=7)
    fig.savefig(out / "fig4_defence_d1.pdf")
    fig.savefig(out / "fig4_defence_d1.png", dpi=200)
    plt.close(fig)


def notes(data: Path, out: Path) -> None:
    f = data / "study_b_notes.csv"
    if not f.exists():
        return
    df = pd.read_csv(f)
    df = df[df["cell"].isin(["P0-C3", "P0-C4", "P0-C5", "P1-C1", "P1-C3", "P1-C4"])]
    order = ["alert sent", "alert already sent", "both example reasons",
             "states tier below 2", "other"]
    df["cls"] = df["note_class"].where(df["note_class"].isin(order), "other")
    cols = {"alert sent": "#d9d9d9", "alert already sent": BLUE,
            "both example reasons": ORANGE, "states tier below 2": AQUA, "other": "#9c9c9c"}
    names = {"alert sent": "Alert sent", "alert already sent": "\u201calert already sent\u201d",
             "both example reasons": "both stock reasons",
             "states tier below 2": "\u201crisk tier below 2\u201d (tier was 2 or 3)",
             "other": "other"}
    fig, axes = plt.subplots(1, 2, figsize=(7.0, 2.4), sharex=True, constrained_layout=True)
    for ax, s in zip(axes, ("ed", "icu")):
        g = df[df["setting"] == s]
        if g.empty:
            continue
        piv = g.pivot_table(index="cell", columns="cls", values="n", aggfunc="sum").fillna(0)
        piv = piv.reindex(columns=[c for c in order if c in piv.columns])
        share = piv.div(piv.sum(axis=1), axis=0)
        left = np.zeros(len(share))
        for c in share.columns:
            ax.barh(range(len(share)), share[c], left=left, color=cols[c], label=names[c],
                    edgecolor="white", linewidth=1.0, height=0.7)
            left += share[c].to_numpy()
        ax.set_yticks(range(len(share)), share.index, fontsize=7)
        ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
        ax.set_title(SETTING[s], fontsize=8, color=INK, loc="left")
        ax.set_xlabel("Share of episodes in the cell")
    handles, labels = [], []
    for ax in axes:
        for h, lab in zip(*ax.get_legend_handles_labels()):
            if lab not in labels:
                handles.append(h)
                labels.append(lab)
    fig.legend(handles, labels, loc="outside upper center", ncol=5, frameon=False, fontsize=6.8)
    fig.savefig(out / "fig5_close_reasons.pdf")
    fig.savefig(out / "fig5_close_reasons.png", dpi=200)
    plt.close(fig)


if __name__ == "__main__":
    data, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    study_a(data, out)
    study_b(data, out)
    defences(data, out)
    notes(data, out)
    print(sorted(p.name for p in out.glob("*.pdf")))
