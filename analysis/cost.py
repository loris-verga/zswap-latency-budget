#!/usr/bin/env python3
"""Cost model of the controller evaluation: cost = (a * DRAM + b * slowdown) / (a + b).

DRAM = mean memory used / the same without a limit (1 - dram_saved); slowdown vs no limit. Both are 1 without a
limit, so "no limit" costs 1 for every (a, b): below 1 is better than giving the app all the memory it wants.
Only the ratio a : b matters (alpha = a / (a + b)). Strategies compared per app:
  same fixed limit    70 % of the peak for every app (the "equal fixed allocation")
  best fixed limit    the cheapest fixed limit (or no limit) for these (a, b), chosen after sweeping all limits
                      (an oracle)
  controller          one target per preference, fixed in advance and the same for every app: speed matters
                      more (a = 1, b = 3) -> T = 5 %, balanced -> T = 10 %, DRAM matters more -> T = 25 %
GAP has fixed limits only in the short runs (campaign/curve, zswap budget 30 %): in the long runs, % of peak never
bound it. phased and skewed have no fixed limits.
Usage (from the repo root):  python3 analysis/cost.py [LONG_DIR] [--out analysis/figures/controller]
Writes cost_table.csv / cost_table.md and fig3_cost.pdf/png.
"""
import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

import long_runs as lr  # noqa: E402
from figs import BLUE, GRAY, ORANGE, TEXT, TEXT2, save, style  # noqa: E402

EQUAL = 70  # % of peak
TARGET_OF = {(1, 3): 0.05, (1, 1): 0.10, (3, 1): 0.25}  # the controller target a user would set for (a, b)
PREFERENCES = ((1, 3, "speed matters more\na = 1, b = 3  →  T = 5 %"), (1, 1, "balanced\na = 1, b = 1  →  T = 10 %"),
               (3, 1, "DRAM matters more\na = 3, b = 1  →  T = 25 %"))


def cost(p, a, b):
    return (a * (1 - p["saved"]) + b * p["slow"]) / (a + b)


def options(df, app, gap_short):
    """{name: {"slow", "saved"}} of every configuration of app: fixed limits and controller targets."""
    o = {"fixed no limit": {"slow": 1.0, "saved": 0.0}}  # the oracle may also choose not to limit
    if app == "gap":
        for l, r in gap_short.iterrows():
            o[f"fixed {l:g} %"] = {"slow": r.slow, "saved": r.dram_saved}
    for l in sorted(df[(df.phase == "fixed") & (df.app == app)].limit_pct.dropna().unique()):
        o[f"fixed {l:g} %"] = lr.summary(df, "fixed", app, f"{app}-t4-l{l:g}")
    for t in lr.TARGETS:
        s = lr.summary(df, lr.controlled(lr.FINAL, t), app)
        if s:
            o[f"T = {t:.0%}"] = s
    return o


def best(o, prefix, a, b):
    keys = [k for k in o if k.startswith(prefix)]
    if not keys:
        return None, float("nan")
    k = min(keys, key=lambda k: cost(o[k], a, b))
    return k, cost(o[k], a, b)


def table(df, gap_short):
    rows = []
    for app in ("memcached", "duckdb", "gap", "phased", "skewed"):
        o = options(df, app, gap_short)
        for a, b, _ in PREFERENCES:
            eq = o.get(f"fixed {EQUAL} %")
            r = {"app": lr.APP_LABEL[app], "a": a, "b": b, "no limit": 1.0,
                 f"fixed {EQUAL} %": cost(eq, a, b) if eq else float("nan")}
            r["best fixed"], r["best fixed cost"] = best(o, "fixed", a, b)
            key = f"T = {TARGET_OF[(a, b)]:.0%}"
            r["controller"], r["controller cost"] = key, cost(o[key], a, b) if key in o else float("nan")
            rows.append(r)
    return pd.DataFrame(rows)


def figure(df, gap_short, out):
    apps = ("memcached", "duckdb", "gap")
    bars = ((f"same fixed limit for every app ({EQUAL} % of peak)", ORANGE),
            ("best fixed limit for this app, or none (found by sweeping all limits)", GRAY),
            ("controller, target set by the preference (T = 5 / 10 / 25 %)", BLUE))
    top = 1.35
    fig, axes = plt.subplots(1, 3, figsize=(11, 3.9), sharey=True, constrained_layout=True)
    w = 0.26
    for ax, (a, b, title) in zip(axes, PREFERENCES):
        ax.axhline(1, color=TEXT2, lw=1.2, ls="--", zorder=1)
        ax.text(-0.45, 1.01, "no limit", ha="left", va="bottom", fontsize=7.5, color=TEXT2)
        for i, app in enumerate(apps):
            o = options(df, app, gap_short)
            eq = o.get(f"fixed {EQUAL} %")
            vals = [(cost(eq, a, b) if eq else None, f"{EQUAL} %"), best(o, "fixed", a, b)[::-1],
                    (cost(o[f"T = {TARGET_OF[(a, b)]:.0%}"], a, b), f"T = {TARGET_OF[(a, b)]:.0%}")]
            real = [cost(p, a, b) for k, p in o.items() if k.startswith("fixed") and k != "fixed no limit"]
            if app == "gap" and real:  # the oracle chose no limit: say what an actual limit costs
                ax.text(i, 1.19, f"any fixed limit\ncosts ≥ {min(real):.2f}\n(short runs)", ha="center",
                        va="bottom", fontsize=7, color=TEXT2)
            for j, ((v, choice), (_, color)) in enumerate(zip(vals, bars)):
                x = i + (j - 1) * w
                if v is None:
                    ax.text(x, 0.03, "not run", rotation=90, ha="center", va="bottom", fontsize=7, color=TEXT2)
                    continue
                ax.bar(x, min(v, top), w - 0.03, color=color, zorder=2)
                txt = f"{v:.2f}" + ("\n(off scale)" if v > top else "")
                ax.text(x, min(v, top) + 0.015, txt, ha="center", va="bottom", fontsize=7, color=TEXT)
                if j:  # which limit or target was cheapest
                    name = choice.replace("fixed ", "")
                    ax.text(x, 0.03, name, rotation=90, ha="center", va="bottom", fontsize=7,
                            color="white" if j == 2 else TEXT)
        ax.set_xticks(range(len(apps)), [lr.APP_LABEL[x] for x in apps])
        ax.set_title(title, fontsize=9.5)
        ax.grid(axis="x", visible=False)
        ax.tick_params(axis="x", length=0)
    axes[0].set_ylim(0, top + 0.12)
    axes[0].set_ylabel("cost relative to no limit\n(lower is better)")
    handles = [plt.Rectangle((0, 0), 1, 1, color=c) for _, c in bars]
    fig.legend(handles, [lab for lab, _ in bars], loc="outside lower center", ncol=3, fontsize=8)
    fig.suptitle("cost = (a · DRAM + b · slowdown) / (a + b),  DRAM and slowdown relative to no limit",
                 fontsize=9.5, color=TEXT)
    save(fig, out, "fig3_cost")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("long_dir", nargs="?", default=str(lr.DEFAULT_DIR))
    p.add_argument("--out", default=str(lr.ROOT / "analysis/figures/controller"))
    a = p.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    style()
    df = lr.load(a.long_dir)
    gap_short = lr.short_gap_curve(Path(a.long_dir).parent)
    t = table(df, gap_short)
    t.round(3).to_csv(out / "cost_table.csv", index=False)
    (out / "cost_table.md").write_text(t.round(3).fillna("—").to_markdown(index=False) + "\n")
    figure(df, gap_short, out)
    print(t.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
