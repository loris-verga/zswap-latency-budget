import re
import sys
from pathlib import Path
from types import SimpleNamespace
import pandas as pd

# Add the experiment/ to syspath in order to have access to swap_metric 
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "experiments"))
from zswap_metrics import parse_trace, workload_performance
from campaign import APPS


def load_trace(path):
    """Read a trace.json file and return two DataFrames: (stats, hist)"""
    stats, hist = [], []
    with open(path) as f:
        for _, second_stats, second_hist in parse_trace(f):
            stats.extend(second_stats)
            hist.extend(second_hist)
    return pd.DataFrame(stats), pd.DataFrame(hist)


def add_cgroup_names(df, path):
    """Add a "name" column to df by joining its cgroup_id with the cgroups.csv
    file written in the VM (cgroup_id,name; the root cgroup has an empty name)."""
    cgroups = pd.read_csv(path, keep_default_na=False)
    cgroups["name"] = cgroups["name"].replace("", "/ (root)")
    return df.merge(cgroups, on="cgroup_id", how="left")


# Columns of metrics.csv that only grow (counters)
COUNTERS = ["zswpin", "zswpout", "zswpwb", "pswpin", "pswpout", "psi_some_us", "psi_full_us"]


def load_run(run_dir):
    """Load a results folder written by experiments/run_apps.py (e.g. "../results/validation/750M").

    Return an object with:
      .apps     one row per application (run.csv): name, memory_max, zswap_max, traced, max_pool_percent,
                start, end, exit_code, oom_kills, memory_peak, duration (s) of its workload,
                and its own performance read from its log 
      .start    when the first workload started (CLOCK_MONOTONIC, s)
      .seconds  one row per second and per watched cgroup: the kernel metrics (metrics.csv) and the eBPF
                measurements (trace.json) of the same second, side by side.
      .controller  the controller's decisions (controller.csv), None for a run without the controller
      .stats    eBPF stats per second, cgroup, operation and sync, for every cgroup
      .hist     eBPF histograms per second, cgroup, operation, sync and bucket
    """
    # Get the result folder of the run 
    run_dir = Path(run_dir)
    # 1. Information of run for each cgroup 
    apps = pd.read_csv(run_dir / "run.csv")
    apps["duration"] = apps["end"] - apps["start"]
    # The application's own performance, from its log 
    perf = pd.DataFrame([workload_performance(run_dir / f"{name}.log") for name in apps["name"]], index=apps.index)
    apps = apps.join(perf)
    start = apps["start"].min()
    controller = None
    if (run_dir / "controller.csv").exists():
        controller = pd.read_csv(run_dir / "controller.csv")
        controller["t_rel"] = controller["t"] - start  # same clock as the trace
    if not (run_dir / "trace.json").exists():  # --no-trace: no kernel metrics, no eBPF measurements
        return SimpleNamespace(apps=apps, start=start, controller=controller)
    cgroups = run_dir / "cgroups.csv"



    # 2. Kernel metrics: 
    # round_trip: read t back exactly as written, so it matches the t of the trace in the merge below
    seconds = pd.read_csv(run_dir / "metrics.csv", float_precision="round_trip")
    seconds[COUNTERS] = seconds.groupby("cgroup_id")[COUNTERS].diff()
    # Remove the first row of each cgroup (it has no previous row, so no difference), then make the counters integers again
    seconds = seconds.dropna(subset=COUNTERS).astype(dict.fromkeys(COUNTERS, int))

    # 3. Output of ebpf trace 
    stats, hist = load_trace(run_dir / "trace.json")

    # One column per operation and measure, sync and background work summed; 0 for seconds without activity
    ebpf_columns = ["compress_count", "compress_ns", "decompress_count", "decompress_ns"]
    if len(stats):
        ebpf = stats.pivot_table(index=["t", "cgroup_id"], columns="operation",
                                 values=["count", "total_ns"], aggfunc="sum")
        ebpf.columns = [f"{operation}_{'ns' if value == 'total_ns' else value}" for value, operation in ebpf.columns]
        seconds = seconds.merge(ebpf.reset_index(), on=["t", "cgroup_id"], how="left")
    # reindex creates the columns of an operation that never happened in the run
    seconds[ebpf_columns] = seconds.reindex(columns=ebpf_columns).fillna(0).astype(int)

    def finish(df):
        """Add two columns to a table: the cgroup's name, and t_rel = seconds since the first workload started
        (t is the VM's clock, seconds since boot)."""
        if df.empty:
            return df
        df = add_cgroup_names(df, cgroups)
        df["t_rel"] = df["t"] - start
        return df

    return SimpleNamespace(apps=apps, start=start, controller=controller, seconds=finish(seconds),
                           stats=finish(stats), hist=finish(hist))



# Name of a run folder of experiments/campaign.py: thread count, level (threads and together phases only), round
RUN_NAME = re.compile(r"(?:^|-)t(?P<threads>\d+)(?:-(?P<level>light|strong|none))?-.*?r(?P<round>\d+)$")


def load_runs(results):
    """Load every run of a campaign of experiments/campaign.py (e.g. "../results/campaign": <phase>/<run>/).

    Return two DataFrames:
      runs  one row per run and application:
              phase, run (folder name), app, threads, level, round
              limit        memory.max in % of the app's peak memory (highest memory.peak of its reference runs)
              budget       memory.zswap.max in % of memory.max
              status       ok, cut (stopped after 5x its reference duration), oom (OOM-killed) or failed
              duration     s
              performance  the app's own measure (APPS[app]["perf"]: memcached requests/s, GAP s per trial,
                           DuckDB s of queries), only for status ok
              slowdown     how many times slower than the median of its reference runs at the same thread count
              memory_peak, memory_mean  highest memory.peak of its cgroup, and mean memory.current while it ran (bytes)
              psi_some, psi_full  share of the time some / all of its threads waited for memory
              compress_count, decompress_count, compress_s, decompress_s  zswap operations on its pages and time in
                           them (eBPF), all threads
              sync_s       part of that time in its own threads (it waited for the operation)
              ratio        compression ratio of its pages in zswap (size before / after)
              writeback, disk_in  pages written back from zswap to the swap disk, pages read from the swap disk
      hist  latency histograms of each run and application: phase, run, app, operation, sync, min_ns, max_ns, count
    Rows only count the seconds while the application ran."""
    rows, hists = [], []
    for run_dir in sorted(path.parent for path in Path(results).glob("*/*/run.csv")):
        name = RUN_NAME.search(run_dir.name)
        run = load_run(run_dir)
        for app in run.apps.itertuples():
            seconds = run.seconds[(run.seconds["name"] == app.name) & run.seconds["t"].between(app.start, app.end)]
            stats = run.stats[(run.stats["name"] == app.name) & run.stats["t"].between(app.start, app.end)] \
                if len(run.stats) else pd.DataFrame(columns=["operation", "sync", "count", "total_ns"])
            status = "cut" if app.timed_out else "oom" if app.oom_kills else "ok" if app.exit_code == 0 else "failed"
            ns = stats.groupby("operation")["total_ns"].sum()
            row = {"phase": run_dir.parent.name, "run": run_dir.name, "app": app.name,
                   "threads": int(name["threads"]), "level": name["level"], "round": int(name["round"]),
                   "memory_max": pd.to_numeric(app.memory_max, errors="coerce"),
                   "zswap_max": pd.to_numeric(app.zswap_max, errors="coerce"), "memory_peak": app.memory_peak,
                   "status": status, "duration": app.duration, "memory_mean": seconds["memory_current"].mean(),
                   "performance": getattr(app, APPS[app.name]["perf"][0], float("nan")) if status == "ok"
                   else float("nan"),
                   "psi_some": seconds["psi_some_us"].sum() / 1e6 / len(seconds),
                   "psi_full": seconds["psi_full_us"].sum() / 1e6 / len(seconds)}
            for operation in ("compress", "decompress"):
                row[f"{operation}_count"] = stats.loc[stats["operation"] == operation, "count"].sum()
                row[f"{operation}_s"] = ns.get(operation, 0) / 1e9
            row["sync_s"] = stats.loc[stats["sync"] == 1, "total_ns"].sum() / 1e9
            row["ratio"] = seconds["zswapped"].sum() / seconds["zswap"].sum() if seconds["zswap"].sum() else float("nan")
            row["writeback"], row["disk_in"] = seconds["zswpwb"].sum(), seconds["pswpin"].sum()
            rows.append(row)
            if len(run.hist):
                hist = run.hist[(run.hist["name"] == app.name) & run.hist["t"].between(app.start, app.end)]
                hists.append(hist.groupby(["operation", "sync", "min_ns", "max_ns"], as_index=False)["count"].sum()
                             .assign(phase=row["phase"], run=row["run"], app=app.name))
    runs = pd.DataFrame(rows)

    reference = runs[runs["phase"] == "ref"]
    peak = reference.groupby("app")["memory_peak"].max()
    runs["limit"] = (200 * runs["memory_max"] / runs["app"].map(peak)).round() / 2
    runs["budget"] = (100 * runs["zswap_max"] / runs["memory_max"]).round()
    base = reference.groupby(["app", "threads"])["performance"].median()
    base = pd.Series(list(zip(runs["app"], runs["threads"])), index=runs.index).map(base)
    higher_is_better = runs["app"].map(lambda app: APPS[app]["perf"][1])
    runs["slowdown"] = (base / runs["performance"]).where(higher_is_better, runs["performance"] / base)
    columns = ["phase", "run", "app", "threads", "level", "round", "limit", "budget", "status", "duration",
               "performance", "slowdown", "memory_peak", "memory_mean", "psi_some", "psi_full", "compress_count", "decompress_count",
               "compress_s", "decompress_s", "sync_s", "ratio", "writeback", "disk_in"]
    hist = pd.concat(hists, ignore_index=True)[["phase", "run", "app", "operation", "sync", "min_ns", "max_ns", "count"]]
    return runs[columns], hist

def compare_ebpf_with_kernel(run):
    """Check that the eBPF trace counts the same zswap operations as the kernel.
    Return run.seconds  with three more columns:
      zswpin_zswpwb    decompressions counted by the kernel = zswpin + zswpwb
      compress_diff    compress_count - zswpout: compressions counted by eBPF minus those counted by the kernel
      decompress_diff  decompress_count - zswpin_zswpwb: the same for decompressions
      """
    s = run.seconds
    return s.assign(zswpin_zswpwb=s["zswpin"] + s["zswpwb"],
                    compress_diff=s["compress_count"] - s["zswpout"],
                    decompress_diff=s["decompress_count"] - s["zswpin"] - s["zswpwb"])


def ops_by_cgroup(run):
    """Totals over the run per cgroup of the number of operations, total time and average time per operation"""
    totals = run.stats.groupby(["name", "operation", "sync"], as_index=False)[["count", "total_ns"]].sum()
    totals["average_ns"] = totals["total_ns"] / totals["count"]
    return totals


def load_bpf_progs(run_dir):
    """Read bpf_progs.json of a run with one row per BPF program of the trace and with recursion_misses included"""
    progs = pd.read_json(Path(run_dir) / "bpf_progs.json")
    progs = progs[progs["type"].isin(["tracing", "perf_event"])].copy()
    for counter in ["recursion_misses", "run_cnt", "run_time_ns"]:
        progs[counter] = progs[counter].fillna(0).astype(int) if counter in progs else 0
    return progs[["id", "type", "name", "recursion_misses", "run_cnt", "run_time_ns"]].reset_index(drop=True)
