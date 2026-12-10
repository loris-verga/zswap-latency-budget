"""Figures of the workload analysis (workload_analysis.ipynb)."""
import matplotlib.pyplot as plt
import pandas as pd

# One color and one marker per workload. The colors are the first three of a categorical palette checked for colour
# blindness; two of them have a low contrast on white, so each line also gets a direct label and its own marker.
COLORS = {"memcached": "#257de0", "gap": "#f47230", "duckdb": "#00b894"}
MARKERS = {"memcached": "o", "gap": "s", "duckdb": "^"}


def curve_slowdown(runs, threads=4):
    """The slowdown of each workload alone at each memory limit of the curve phase (runs from load_runs).

    One row per workload and limit: app, limit (% of the peak memory), median, min and max slowdown of the runs that
    finished, and failed, the number of runs that did not finish (OOM-killed or stopped). The reference runs at the
    same thread count are the limit 100 %."""
    curve = pd.concat([runs[runs["phase"] == "curve"],
                       runs[(runs["phase"] == "ref") & (runs["threads"] == threads)].assign(limit=100)])
    finished = curve["status"] == "ok"
    slowdown = curve[finished].groupby(["app", "limit"])["slowdown"].agg(["median", "min", "max"])
    failed = curve.assign(failed=~finished).groupby(["app", "limit"])["failed"].sum()
    return pd.concat([slowdown, failed], axis=1).reset_index()


def plot_slowdown_curve(curve):
    """Plot the slowdown against the memory limit (curve from curve_slowdown): one line per workload with the median,
    a band for the range, and a cross at the top for the limits where no run finished. The left panel shows all the
    limits, the right one zooms on 90 to 100 %. Return the figure."""
    fig, (full, zoom) = plt.subplots(1, 2, figsize=(10, 4.2), sharey=True, gridspec_kw={"width_ratios": [3, 1.2]})
    for ax in (full, zoom):
        for app, color in COLORS.items():
            c = curve[curve["app"] == app]
            ax.fill_between(c["limit"], c["min"], c["max"], color=color, alpha=0.12, linewidth=0)
            ax.plot(c["limit"], c["median"], color=color, linewidth=2, marker=MARKERS[app], markersize=6,
                    markeredgecolor="white", markeredgewidth=1.5)
            for limit in c.loc[c["median"].isna(), "limit"]:
                ax.plot(limit, 6.3, marker="x", color=color, markersize=8, markeredgewidth=2)
        ax.grid(color="#e5e5e5", linewidth=1)
        ax.set_axisbelow(True)
        ax.spines[["top", "right"]].set_visible(False)
    full.set_xlim(101, 33)
    zoom.set_xlim(100.3, 89.5)
    full.set_ylim(0.8, 6.6)
    full.text(42, 6.3, "memcached did not finish", color="#444444", va="center", ha="right", fontsize=9)
    for app in COLORS:  # the name of each workload at the end of its line
        last = curve[(curve["app"] == app) & curve["median"].notna()].sort_values("limit").iloc[0]
        full.annotate(app, (last["limit"], last["median"]), xytext=(6, 0), textcoords="offset points",
                      va="center", fontsize=9, color="#191919")
    full.set_xlabel("Memory limit (% of peak memory)")
    zoom.set_xlabel("Memory limit (%), zoom")
    full.set_ylabel("Slowdown (x)")
    fig.suptitle("Slowdown of each workload alone at 4 threads, by memory limit")
    fig.tight_layout()
    return fig
