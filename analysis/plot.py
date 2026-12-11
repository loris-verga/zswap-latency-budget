"""Figures of the workload analysis (workload_analysis.ipynb)."""
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter
import pandas as pd

# One color and one marker per workload. The colors are the first three of a categorical palette checked for colour
# blindness; two of them have a low contrast on white, so each line also gets a direct label and its own marker.
COLORS = {"memcached": "#257de0", "gap": "#f47230", "duckdb": "#00b894"}
MARKERS = {"memcached": "o", "gap": "s", "duckdb": "^"}


def curve_slowdown(runs, threads=4):
    """The slowdown of each workload alone at each memory limit of the curve phase (runs from load_runs).

    One row per workload and limit: app, limit (% of the peak memory), median, min and max slowdown of the runs that
    finished, saved, their median memory saved (saved_pct), and failed, the number of runs that did not finish
    (OOM-killed or stopped). The reference runs at the same thread count are the limit 100 %."""
    curve = pd.concat([runs[runs["phase"] == "curve"],
                       runs[(runs["phase"] == "ref") & (runs["threads"] == threads)].assign(limit=100)])
    finished = curve["status"] == "ok"
    slowdown = curve[finished].groupby(["app", "limit"])["slowdown"].agg(["median", "min", "max"])
    saved = curve[finished].groupby(["app", "limit"])["saved_pct"].median().rename("saved")
    failed = curve.assign(failed=~finished).groupby(["app", "limit"])["failed"].sum()
    return pd.concat([slowdown, saved, failed], axis=1).reset_index()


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


def plot_savings(curve):
    """Plot the slowdown against the memory saved (curve from curve_slowdown): one line per workload, one point per
    limit where its runs finished, with the median of the runs. Return the figure."""
    fig, ax = plt.subplots(figsize=(7, 4.2))
    for app, color in COLORS.items():
        c = curve[(curve["app"] == app) & curve["median"].notna()].sort_values("saved")
        ax.plot(c["saved"], c["median"], color=color, linewidth=2, marker=MARKERS[app], markersize=6,
                markeredgecolor="white", markeredgewidth=1.5)
        last = c.iloc[-1]  # the name of the workload at the end of its line
        ax.annotate(app, (last["saved"], last["median"]), xytext=(6, 0), textcoords="offset points",
                    va="center", fontsize=9, color="#191919")
    ax.grid(color="#e5e5e5", linewidth=1)
    ax.set_axisbelow(True)
    ax.spines[["top", "right"]].set_visible(False)
    ax.set_xlim(-2, 62)
    ax.set_ylim(0.8, 6.2)
    ax.set_xlabel("Memory saved (% of the memory used without a limit)")
    ax.set_ylabel("Slowdown (x)")
    ax.set_title("Slowdown against memory saved, each workload alone at 4 threads")
    fig.tight_layout()
    return fig


def plot_latency(hist):
    """Plot the distribution of the compression and decompression times of each workload (rows of the hist of
    load_runs): one panel per operation, one line per workload, with the share of its operations in each bucket,
    placed at the start of the bucket. Return the figure."""
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.8), sharey=True)
    for ax, operation, title in zip(axes, ["compress", "decompress"], ["Compression", "Decompression"]):
        for app, color in COLORS.items():
            buckets = hist[(hist["app"] == app) & (hist["operation"] == operation)].groupby("min_ns")["count"].sum()
            ax.plot(buckets.index / 1000, 100 * buckets / buckets.sum(), color=color, linewidth=2, marker=MARKERS[app],
                    markersize=6, markeredgecolor="white", markeredgewidth=1.5, label=app)
        ax.set_xscale("log", base=2)
        ax.set_xlim(0.2, 70)
        ax.xaxis.set_major_formatter(FuncFormatter(lambda x, _: f"{x:g}"))
        ax.grid(color="#e5e5e5", linewidth=1)
        ax.set_axisbelow(True)
        ax.spines[["top", "right"]].set_visible(False)
        ax.set_title(title)
        ax.set_xlabel("Time, start of its bucket (us)")
    axes[0].set_ylabel("Share of the operations (%)")
    axes[0].legend(frameon=False)
    fig.suptitle("Time of one zswap operation, each workload alone at 4 threads")
    fig.tight_layout()
    return fig


def plot_signals(signals):
    """Plot the slowdown against PSI, the time in zswap operations and the pages brought back from zswap or the swap
    disk (signals: one row per workload and limit, with slowdown, psi_pct, zswap_pct and back_k). One panel per measure, one line per
    workload, from its highest limit to its lowest. Return the figure."""
    measures = [("psi_pct", "PSI some (% of the time)"), ("zswap_pct", "Time in zswap operations (% of thread time)"),
                ("back_k", "Pages brought back (thousand/s)")]
    fig, axes = plt.subplots(1, 3, figsize=(12, 3.9), sharey=True)
    for ax, (column, label) in zip(axes, measures):
        for app, color in COLORS.items():
            s = signals[signals["app"] == app].sort_values("limit", ascending=False)
            ax.plot(s[column], s["slowdown"], color=color, linewidth=2, marker=MARKERS[app], markersize=6,
                    markeredgecolor="white", markeredgewidth=1.5, label=app)
        ax.grid(color="#e5e5e5", linewidth=1)
        ax.set_axisbelow(True)
        ax.spines[["top", "right"]].set_visible(False)
        ax.set_xlabel(label)
    axes[0].set_ylabel("Slowdown (x)")
    axes[0].legend(frameon=False)
    fig.suptitle("Slowdown against what the kernel and the trace measure, each workload alone at 4 threads")
    fig.tight_layout()
    return fig
