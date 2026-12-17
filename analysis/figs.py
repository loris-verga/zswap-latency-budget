#!/usr/bin/env python3
"""Figures of the controller evaluation (long runs). Captions: figures/controller/CAPTIONS.md.

Usage (from the repo root):  python3 analysis/figs.py [LONG_DIR] [--out analysis/figures/controller]
  fig1_frontier     DRAM saved vs slowdown: fixed limits vs the controller at 3 targets
  fig2_target       achieved slowdown vs target (solo, together, held-out apps)
  fig4_timeseries   memory.high, usage and PSI over one run (memcached, phased)
  fig5_step         step size 3 / 6 / 12 %
  versions.md       the controller versions at T = 10 %
fig3 (cost model) is made by cost.py.
"""
import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

import long_runs as lr  # noqa: E402

BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"  # validated categorical slots 1-3 (all pairs, CVD-safe)
GRAY, LIGHT, TEXT, TEXT2 = "#8a8a8a", "#d9d9d9", "#191919", "#666666"


def style():
    plt.rcParams.update({
        "font.size": 9.5, "axes.titlesize": 10.5, "axes.titleweight": "bold", "axes.labelsize": 9.5,
        "axes.edgecolor": TEXT2, "axes.labelcolor": TEXT, "xtick.color": TEXT2, "ytick.color": TEXT2,
        "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "grid.color": "#ececec",
        "grid.linewidth": 0.8, "axes.axisbelow": True, "legend.frameon": False, "legend.fontsize": 8.5,
        "lines.linewidth": 2, "lines.markersize": 7, "savefig.bbox": "tight", "savefig.dpi": 200,
        "font.family": "sans-serif", "pdf.fonttype": 42})


def save(fig, out, name):
    for ext in ("pdf", "png"):
        fig.savefig(out / f"{name}.{ext}")
    plt.close(fig)


def errbar(ax, s, color, marker="o", label=None, filled=True, z=3):
    ax.errorbar(s["slow"], 100 * s["saved"], xerr=[[s["slow"] - s["slow_min"]], [s["slow_max"] - s["slow"]]],
                fmt=marker, color=color, mfc=color if filled else "white", mec=color, mew=1.6, ms=7,
                elinewidth=1.2, capsize=0, label=label, zorder=z)


# Label offsets (points) chosen by hand so that no two labels collide; default (8, -3), to the right.
LABEL_AT = {("memcached", 50): (-8, -3), ("memcached", 45): (-8, 0), ("memcached", 35): (-8, 4),
            ("memcached", "T5"): (-8, -3), ("memcached", "T10"): (8, -4), ("memcached", "T25"): (8, -2),
            ("duckdb", 75): (-8, -6), ("duckdb", 70): (-8, 2), ("duckdb", 67.5): (0, 7), ("duckdb", 65): (0, 7),
            ("duckdb", "T5"): (8, -8), ("duckdb", "T25"): (2, 9),
            ("gap", "T5"): (4, 14), ("gap", "T25"): (0, 8), ("gap", "none"): (-7, 5)}
XMAX = 1.75  # shared slowdown axis; GAP's fixed limits (3.1-5.7x) are drawn at the edge


def label(ax, app, key, text, x, y, **kw):
    dx, dy = LABEL_AT.get((app, key), (8, -3))
    ax.annotate(text, (x, y), xytext=(dx, dy), textcoords="offset points", fontsize=7.5,
                ha="right" if dx < 0 else "left" if dx > 0 else "center", **kw)


def fig1_frontier(df, out, gap_short):
    fig, axes = plt.subplots(1, 3, figsize=(11, 3.8), sharex=True, sharey=True, constrained_layout=True)
    for ax, app in zip(axes, ("memcached", "duckdb", "gap")):
        ref = lr.summary(df, "ref", app, f"{app}-t4")
        none = {**ref, "slow": 1.0, "slow_min": 1.0, "slow_max": 1.0, "saved": 0.0}
        if app == "gap":  # fixed limits only in the short runs, all far off scale
            errbar(ax, none, GRAY, "s", None, filled=False)
            label(ax, app, "none", "no limit", 1.0, 0.0, color=TEXT2)
            for l in (99.5, 90.0):
                p = gap_short.loc[l]
                ax.plot(XMAX - 0.02, 100 * p.dram_saved, ">", color=GRAY, mfc="white", mew=1.6, ms=7,
                        clip_on=False, zorder=3)
                ax.annotate(f"{l:g} % of peak: {p.slow:.1f}× →", (XMAX - 0.02, 100 * p.dram_saved), xytext=(-10, 4),
                            textcoords="offset points", fontsize=7.5, color=TEXT2, ha="right")
            ax.text(XMAX - 0.03, 30, "Fixed limits (short runs):\nevery limit from 99.5 % to\n90 % of the peak "
                    "costs 3.1–5.7×,\nfar off this scale", ha="right", va="center", fontsize=8, color=TEXT2)
        else:
            fixed = df[(df.phase == "fixed") & (df.app == app)].limit_pct.dropna().unique()
            pts = [(100.0, none)] + [(l, lr.summary(df, "fixed", app, f"{app}-t4-l{l:g}"))
                                     for l in sorted(fixed, reverse=True)]
            ax.plot([p["slow"] for _, p in pts], [100 * p["saved"] for _, p in pts], color=GRAY, lw=1.5, zorder=2)
            for i, (l, p) in enumerate(pts):
                errbar(ax, p, GRAY, "s", "fixed limit (% of the app's peak)" if i == 1 else None, filled=False)
                label(ax, app, l, "no limit" if l == 100 else f"{l:g} %", p["slow"], 100 * p["saved"], color=TEXT2)
        for i, t in enumerate(lr.TARGETS):
            s = lr.summary(df, lr.controlled(lr.FINAL, t), app)
            errbar(ax, s, BLUE, "o", "controller, slowdown target T" if i == 0 else None, z=4)
            if app in ("gap", "duckdb") and t == 0.10:
                continue  # on top of T = 5 %: one label for both
            text = "T = 5 % and 10 %" if app in ("gap", "duckdb") and t == 0.05 else f"T = {t:.0%}"
            label(ax, app, f"T{round(t * 100)}", text, s["slow"], 100 * s["saved"], color=BLUE, fontweight="bold")
        ax.set_title(lr.APP_LABEL[app])
        ax.set_xlabel("slowdown vs no limit (×)")
    axes[0].set_xlim(0.9, XMAX)
    axes[0].set_ylim(-3, 70)
    axes[0].set_ylabel("DRAM saved (% of mean usage)")
    axes[0].legend(loc="lower right")
    save(fig, out, "fig1_frontier")


def _runs(df, phase, app):
    s = df[(df.phase == phase) & (df.app == app) & (df.threads == (1 if app in ("phased", "skewed") else 4))]
    return 100 * (s.slow_eval - 1)


def fig2_target(df, out):
    apps = (("memcached", BLUE, "o"), ("duckdb", ORANGE, "D"), ("gap", AQUA, "^"))
    gap = 0.55  # between points of a group
    # x positions: (target, kind, app, x)
    pts, x, centers, spans = [], 0.0, [], []
    for t in lr.TARGETS:
        kinds = ["alone"] + (["together", "held-out"] if t == 0.10 else [])
        start = x
        for kind in kinds:
            for app in ((a for a, _, _ in apps) if kind != "held-out" else ("phased",)):
                pts.append((t, kind, app, x))
                x += gap
            x += 0.35
        spans.append((t, start - 0.35, x - 0.35 - gap + 0.35))
        centers.append((start + x - 0.35 - gap) / 2)
        x += 0.9
    fig, ax = plt.subplots(figsize=(9, 4.2), constrained_layout=True)
    top = 30
    for t, a, b in spans:
        ax.fill_between([a, b], 100 * t, top, color="#f4f4f4", zorder=0)
        ax.plot([a, b], [100 * t] * 2, color=TEXT2, ls="--", lw=1.3, zorder=1)
        ax.text(b, 100 * t + 0.4, f"target {t:.0%}", ha="right", va="bottom", fontsize=7.5, color=TEXT2)
    color = {a: c for a, c, _ in apps} | {"phased": GRAY}
    marker = {a: m for a, _, m in apps} | {"phased": "*"}
    for t, kind, app, xx in pts:
        phase = f"together-{lr.FINAL}-t10" if kind == "together" else lr.controlled(lr.FINAL, t)
        runs = _runs(df, phase, app)
        ax.plot([xx] * len(runs), runs, "o", color=color[app], alpha=0.4, ms=3.5, mew=0, zorder=2)
        ax.plot(xx, runs.median(), marker[app], color=color[app], mec=color[app],
                mfc="white" if kind == "together" else color[app], mew=1.8, ms=10 if app == "phased" else 8, zorder=4)
    for kind, lab in (("alone", "alone"), ("together", "together"), ("held-out", "held-out")):
        xs = [xx for t, k, _, xx in pts if t == 0.10 and k == kind]
        ax.text(sum(xs) / len(xs), -0.035, lab, ha="center", va="top", fontsize=7.5, color=TEXT2,
                transform=ax.get_xaxis_transform())
    handles = [plt.Line2D([], [], marker=m, color=c, ls="", ms=8, label=lr.APP_LABEL[a]) for a, c, m in apps]
    handles += [plt.Line2D([], [], marker="o", color=TEXT2, mfc="white", mew=1.6, ls="", ms=8,
                           label="hollow: the three apps run together"),
                plt.Line2D([], [], marker="*", color=GRAY, ls="", ms=10, label="phased (held-out app)"),
                plt.Line2D([], [], marker="o", color=TEXT2, alpha=0.4, ls="", ms=3.5, mew=0,
                           label="small dots: individual runs")]
    ax.legend(handles=handles, loc="upper left", bbox_to_anchor=(1.01, 1), fontsize=8)
    ax.set_xticks(centers, [f"T = {t:.0%}" for t in lr.TARGETS])
    ax.tick_params(axis="x", length=0, pad=18, labelsize=10, labelcolor=TEXT)
    ax.set_xlim(-0.6, x - 0.5)
    ax.set_ylim(-2, top)
    ax.grid(axis="x", visible=False)
    ax.set_ylabel("achieved slowdown (% extra run time)")
    ax.set_xlabel("slowdown target")
    save(fig, out, "fig2_target")


def _series(d, app):
    run = pd.read_csv(f"{d}/run.csv").iloc[0]
    cg = pd.read_csv(f"{d}/cgroups.csv")
    m = pd.read_csv(f"{d}/metrics.csv")
    m = m[m.cgroup_id == cg[cg.name == app].cgroup_id.iloc[0]]
    c = pd.read_csv(f"{d}/controller.csv")
    c = c[(c.name == app) & (c.t >= run.start) & (c.t <= run.end)]
    t0 = float(run.start)
    high = pd.to_numeric(c.high, errors="coerce") / 2**20
    return (m.t - t0, m.memory_current / 2**20, c.t - t0, high, c.psi_pct, c.threshold_pct.iloc[0], t0, run)


def fig4_timeseries(df, out):
    cases = [("memcached", f"{lr.controlled(lr.FINAL, 0.10)}", "memcached-t4-r1"),
             ("phased", f"{lr.controlled(lr.FINAL, 0.10)}", "phased-t1-r1")]
    fig, axes = plt.subplots(2, 2, figsize=(11, 5), sharex="col", constrained_layout=True,
                             gridspec_kw={"height_ratios": [2, 1]})
    long_dir = Path(df.dir.iloc[0]).parent.parent
    for col, (app, phase, run) in enumerate(cases):
        d = long_dir / phase / run
        mt, mem, ct, high, psi, thr, t0, r = _series(d, app)
        top, bot = axes[0, col], axes[1, col]
        if app == "phased":
            t = 0.0
            for i, (name, dur) in enumerate((k, v) for k, v in lr.phase_times(d).items() if k != "total"):
                for ax in (top, bot):
                    ax.axvspan(t, t + dur, color="#f4f4f4" if i % 2 == 0 else "white", zorder=0)
                top.text(t + dur / 2, 1.0, name, transform=top.get_xaxis_transform(), ha="center", va="bottom",
                         fontsize=8, color=TEXT2)
                t += dur
        top.plot(mt, mem, color=GRAY, lw=1.4, label="memory used (memory.current)")
        top.step(ct, high, where="post", color=BLUE, lw=2, label="limit set by the controller (memory.high)")
        bot.plot(ct, psi, color=ORANGE, lw=1.6, marker="o", ms=2.5, label="memory PSI some, per 6 s period")
        bot.axhline(thr, color=TEXT2, ls="--", lw=1.2)
        bot.text(ct.iloc[-1], thr, f"threshold {thr:.2f} %", ha="right", va="bottom", fontsize=7.5, color=TEXT2)
        top.set_title(f"{lr.APP_LABEL[app]}, target T = 10 %", pad=14 if app == "phased" else 6)
        top.set_ylim(0, None)
        top_psi = min(30, max(psi.max() * 1.1, thr * 3))
        bot.set_ylim(0, top_psi)
        if psi.max() > top_psi:
            bot.text(0.27, 0.96, f"peaks off scale (up to {psi.max():.0f} %)", transform=bot.transAxes,
                     fontsize=7.5, color=TEXT2, va="top")
        bot.set_xlabel("time since the start of the run (s)")
    axes[0, 0].set_ylabel("memory (MB)")
    axes[1, 0].set_ylabel("stalled time (%)")
    axes[0, 0].legend(loc="lower left")
    axes[1, 0].legend(loc="upper left")
    save(fig, out, "fig4_timeseries")


def fig5_step(df, out):
    steps = [("3 %", "final"), ("6 %", "probe6"), ("12 %", lr.FINAL)]
    fig, (left, right) = plt.subplots(1, 2, figsize=(11, 3.6), constrained_layout=True,
                                      gridspec_kw={"width_ratios": [1, 1.2]})
    for app, color, marker in (("memcached", BLUE, "o"), ("duckdb", ORANGE, "D")):
        pts = [(lab, lr.summary(df, lr.controlled(name, 0.10), app)) for lab, name in steps]
        left.plot([p["slow"] for _, p in pts], [100 * p["saved"] for _, p in pts], color=color, lw=1.2, zorder=2)
        for i, (lab, p) in enumerate(pts):
            left.plot(p["slow"], 100 * p["saved"], marker, color=color, ms=7, zorder=3,
                      label=lr.APP_LABEL[app] if i == 0 else None)
            dx, dy = {("duckdb", "6 %"): (-4, 7), ("duckdb", "12 %"): (4, -12)}.get((app, lab), (6, 4))
            left.annotate(lab, (p["slow"], 100 * p["saved"]), xytext=(dx, dy), textcoords="offset points",
                          fontsize=7.5, color=TEXT, ha="right" if dx < 0 else "left")
    left.axvline(1.10, color=TEXT2, ls="--", lw=1.2)
    left.text(1.10, 57, " target 1.10×", fontsize=7.5, color=TEXT2)
    left.set_xlim(0.98, 1.13)
    left.set_ylim(0, 60)
    left.set_xlabel("slowdown vs no limit (×)")
    left.set_ylabel("DRAM saved (% of mean usage)")
    left.set_title("Larger step: more DRAM saved, same slowdown (T = 10 %)")
    left.legend(loc="upper left")

    long_dir = Path(df.dir.iloc[0]).parent.parent
    ref = lr.phase_times(long_dir / "ref/phased-t1-r1")
    names = ["grow", "hot", "scan", "hot2", "total"]
    width = 0.38
    for j, (lab, name, color) in enumerate((("step 6 %", "probe6", LIGHT), ("step 12 % (final)", lr.FINAL, BLUE))):
        runs = sorted((long_dir / lr.controlled(name, 0.10)).glob("phased-t1-r*"))
        times = pd.DataFrame([lr.phase_times(r) for r in runs])
        ratio = (times.median() / pd.Series(ref))[names]
        x = [i + (j - 0.5) * width for i in range(len(names))]
        bars = right.bar(x, ratio, width - 0.04, color=color, label=lab, zorder=3)
        for b, v in zip(bars, ratio):
            right.text(b.get_x() + b.get_width() / 2, v + 0.03, f"{v:.2f}", ha="center", fontsize=7.5, color=TEXT)
    right.axhline(1, color=TEXT2, lw=1)
    right.set_xticks(range(len(names)), names)
    right.set_ylabel("time vs no limit (×)")
    right.set_ylim(0, 3.2)
    right.grid(axis="x", visible=False)
    right.set_title("phased: the larger step follows the growth phase")
    right.legend(loc="upper right")
    save(fig, out, "fig5_step")


def versions_table(df, out):
    versions = [("v0", "v0", "fixed 3 % step, k = 1"), ("v1", "v1-psi-p9", "proportional step, 60 s pause, k = 1"),
                ("k fitted", "final", "k = 2.2, step 3 %"), ("step 6 %", "step6", "step 6 %"),
                ("backoff", "backoff", "pause doubles after any x ≥ 2"),
                ("probe 6 %", "probe6", "pause doubles only after a failed probe"),
                ("final", lr.FINAL, "probe rule, step 12 %")]
    lines = ["| version | change | memcached | DuckDB | GAP (own trials) | phased |", "|---|---|---|---|---|---|"]
    for lab, name, change in versions:
        cells = []
        for app in ("memcached", "duckdb", "gap", "phased"):
            phase = f"controlled-{name}" + ("" if name == "v1-psi-p9" else "-t10")
            s = lr.summary(df, phase, app)
            cells.append("—" if s is None else f"{s['slow']:.2f}×, {100 * s['saved']:.0f} % saved")
        lines.append(f"| {lab} | {change} | " + " | ".join(cells) + " |")
    text = "Controller versions at target T = 10 % (medians; slowdown vs no limit, DRAM saved vs mean usage).\n\n"
    (out / "versions.md").write_text(text + "\n".join(lines) + "\n")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("long_dir", nargs="?", default=str(lr.DEFAULT_DIR))
    p.add_argument("--out", default=str(lr.ROOT / "analysis/figures/controller"))
    a = p.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    style()
    df = lr.load(a.long_dir)
    bad = df[(df.oom > 0) | df.timed_out]
    if len(bad):
        print("runs with OOM kills or timeouts:\n", bad[["phase", "run", "app"]].to_string())
    fig1_frontier(df, out, lr.short_gap_curve(Path(a.long_dir).parent))
    fig2_target(df, out)
    fig4_timeseries(df, out)
    fig5_step(df, out)
    versions_table(df, out)
    print(f"figures in {out}")


if __name__ == "__main__":
    main()
