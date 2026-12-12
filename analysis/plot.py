"""Figures of the workload analysis (workload_analysis.ipynb)."""
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter, MultipleLocator
import pandas as pd

# One color and one marker per workload. The colors are Paul Tol's high-contrast palette, which colorblind readers can
# tell apart and which stays distinct in grayscale. Its yellow has a low contrast on white, so each line also gets a
# direct label and its own marker, and the yellow goes to duckdb, whose min-max band is too thin to show anyway.
COLORS = {"memcached": "#004488", "gap": "#BB5566", "duckdb": "#DDAA33"}
NAMES = {"memcached": "memcached", "duckdb": "DuckDB", "gap": "GAP"}  # how the report writes each workload
MARKERS = {"memcached": "o", "gap": "s", "duckdb": "^"}

# Sizes of the lines, markers and grid of the notebook figures. save_for_report draws the same figures with the smaller
# sizes of REPORT, at the width of a column or of the page of the report (inches), and in STIX, the Times-like font
# that comes with matplotlib, to match the text of the report.
plt.rcParams.update({"lines.linewidth": 2, "lines.markersize": 6, "lines.markeredgewidth": 1.5, "grid.color": "#e5e5e5",
                     "grid.linewidth": 1})
REPORT = {"font.size": 7, "lines.linewidth": 1.2, "lines.markersize": 3.5, "lines.markeredgewidth": 0.8,
          "grid.linewidth": 0.5, "axes.linewidth": 0.6, "xtick.major.width": 0.6, "ytick.major.width": 0.6,
          "pdf.fonttype": 42, "font.family": "serif", "font.serif": ["STIXGeneral"], "mathtext.fontset": "stix"}
COLUMN, PAGE = 3.33, 7.0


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
            ax.plot(c["limit"], c["median"], color=color, marker=MARKERS[app])
            for limit in c.loc[c["median"].isna(), "limit"]:
                ax.plot(limit, 6.3, marker="x", color=color, markersize=1.3 * plt.rcParams["lines.markersize"],
                        markeredgewidth=plt.rcParams["lines.linewidth"])
        ax.grid(True)
        ax.set_axisbelow(True)
        ax.spines[["top", "right"]].set_visible(False)
    full.set_xlim(101, 33)
    zoom.set_xlim(100.3, 89.5)
    full.set_ylim(0.8, 6.6)
    full.text(42, 6.3, "kernel killed memcached", color="#444444", va="center", ha="right", fontsize="small")
    for app in COLORS:  # the name of each workload at the end of its line
        last = curve[(curve["app"] == app) & curve["median"].notna()].sort_values("limit").iloc[0]
        full.annotate(NAMES[app], (last["limit"], last["median"]), xytext=(6, 0), textcoords="offset points",
                      va="center", fontsize="small", color="#191919")
    full.set_xlabel("Memory limit (% of peak memory)")
    zoom.set_xlabel("Zoom (%)")
    full.set_ylabel("Slowdown (×)")
    fig.suptitle("Slowdown of each workload alone at 4 threads, by memory limit")
    fig.tight_layout()
    return fig


def plot_savings(curve):
    """Plot the slowdown against the memory saved (curve from curve_slowdown): one line per workload, one point per
    limit where its runs finished, with the median of the runs. Return the figure."""
    fig, ax = plt.subplots(figsize=(7, 4.2))
    for app, color in COLORS.items():
        c = curve[(curve["app"] == app) & curve["median"].notna()].sort_values("saved")
        ax.plot(c["saved"], c["median"], color=color, marker=MARKERS[app])
        last = c.iloc[-1]  # the name of the workload at the end of its line
        ax.annotate(NAMES[app], (last["saved"], last["median"]), xytext=(6, 0), textcoords="offset points",
                    va="center", fontsize="small", color="#191919")
    ax.grid(True)
    ax.set_axisbelow(True)
    ax.spines[["top", "right"]].set_visible(False)
    ax.set_xlim(-2, 62)
    ax.set_ylim(0.8, 6.2)
    ax.set_xlabel("Memory saved (% of the memory used without a limit)")
    ax.set_ylabel("Slowdown (×)")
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
            ax.plot(buckets.index / 1000, 100 * buckets / buckets.sum(), color=color, marker=MARKERS[app],
                    label=NAMES[app])
        ax.set_xscale("log", base=2)
        ax.set_xlim(0.2, 70)
        ax.xaxis.set_major_formatter(FuncFormatter(lambda x, _: f"{x:g}"))
        ax.yaxis.set_major_locator(MultipleLocator(25))
        ax.grid(True)
        ax.set_axisbelow(True)
        ax.spines[["top", "right"]].set_visible(False)
        ax.set_title(title)
        ax.set_xlabel("Time, start of its bucket (µs)")
    axes[0].set_ylabel("Share (%)")
    axes[1].legend(frameon=False, loc="center right")
    fig.suptitle("Time of one zswap operation, each workload alone at 4 threads")
    fig.tight_layout()
    return fig


def plot_signals(signals):
    """Plot the slowdown against PSI, the time in zswap operations and the pages brought back from zswap or the swap
    disk (signals: one row per workload and limit, with slowdown, psi_pct, zswap_pct and back_k). One panel per measure,
    one line per workload, from its highest limit to its lowest. Return the figure."""
    measures = [("psi_pct", "PSI some\n(% of the time)"), ("zswap_pct", "Time compressing and decompressing\n(% of thread time)"),
                ("back_k", "Pages brought back\n(thousand/s)")]
    fig, axes = plt.subplots(1, 3, figsize=(12, 3.9), sharey=True)
    for ax, (column, label) in zip(axes, measures):
        for app, color in COLORS.items():
            s = signals[signals["app"] == app].sort_values("limit", ascending=False)
            ax.plot(s[column], s["slowdown"], color=color, marker=MARKERS[app],
                    label=NAMES[app])
        ax.grid(True)
        ax.set_axisbelow(True)
        ax.spines[["top", "right"]].set_visible(False)
        ax.yaxis.set_major_locator(MultipleLocator(1))
        # An explicit line spacing: by default, matplotlib 3.11 spaces the lines of a label by the line height of the
        # font, which is large in STIX.
        ax.set_xlabel(label, linespacing=1.0)
    axes[0].set_ylabel("Slowdown (×)")
    axes[0].legend(frameon=False)
    fig.suptitle("Slowdown against what the kernel and the trace measure, each workload alone at 4 threads")
    fig.tight_layout()
    return fig


def save_for_report(plot, data, path, size):
    """Draw a figure of this module (plot, called on data) with the sizes of REPORT, at size (width, height) in inches,
    and save it as PDF to path. The figure loses its title, which the caption of the report replaces, and its legend
    moves above the panels, where it covers no line."""
    with plt.rc_context(REPORT):
        fig = plot(data)
        fig.set_layout_engine("constrained")
        fig.suptitle("").set_in_layout(False)
        for ax in fig.axes:
            if ax.get_legend():
                ax.get_legend().remove()
                handles, labels = ax.get_legend_handles_labels()
                fig.legend(handles, labels, loc="outside upper center", ncol=len(labels), frameon=False)
        fig.set_size_inches(*size)
        fig.savefig(path)
        plt.close(fig)
