import re
import sys
from pathlib import Path
from types import SimpleNamespace
import pandas as pd

# Add the experiment/ to syspath in order to have access to swap_metric 
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "experiments"))
from zswap_metrics import parse_trace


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


def workload_performance(log_path):
    """The performance of one application, read from its log (<name>.log), as a dict:
      memcached  ops_per_s, avg_ms, p50_ms, p99_ms, p999_ms of the run phase (memtier's last "Totals" line)
      GAP        trial_s, the mean time of one trial ("Average Time")
      DuckDB     queries_s, the time of the queries ("queries:" line)
    Empty for the microbenchmarks: their duration in run.csv is their performance."""
    if not Path(log_path).exists():
        return {}
    text = Path(log_path).read_text(errors="replace").replace("\r", "\n")  # memtier redraws its progress line with \r
    totals = re.findall(r"^Totals\s+(.+)$", text, re.MULTILINE)
    if totals:
        # Columns: Ops/sec Hits/sec Misses/sec Avg.Latency p50 p99 p99.9 KB/sec (latencies in ms)
        ops, _, _, avg, p50, p99, p999, _ = (float(x) for x in totals[-1].split())
        return {"ops_per_s": ops, "avg_ms": avg, "p50_ms": p50, "p99_ms": p99, "p999_ms": p999}
    gap = re.search(r"^Average Time:\s+([\d.]+)", text, re.MULTILINE)
    if gap:
        return {"trial_s": float(gap.group(1))}
    duck = re.search(r"^queries: ([\d.]+) s", text, re.MULTILINE)
    if duck:
        return {"queries_s": float(duck.group(1))}
    return {}


# Columns of metrics.csv that only grow (counters)
COUNTERS = ["zswpin", "zswpout", "zswpwb", "pswpin", "pswpout", "psi_some_us", "psi_full_us"]


def load_run(run_dir):
    """Load a results folder written by experiments/run_apps.py (e.g. "../results/validation/750M").

    Return an object with:
      .apps     one row per application (run.csv): name, memory_max, zswap_max, traced, max_pool_percent,
                start, end, exit_code, oom_kills, memory_peak (runs since 2026-12-09), duration (s) of its workload,
                and its own performance read from its log (workload_performance)
      .start    when the first workload started (CLOCK_MONOTONIC, s)
      .seconds  one row per second and per watched cgroup: the kernel metrics (metrics.csv) and the eBPF
                measurements (trace.json) of the same second, side by side.
      .stats    eBPF stats per second, cgroup, operation and sync, for every cgroup
      .hist     eBPF histograms per second, cgroup, operation, sync and bucket
    """
    # Get the result folder of the run 
    run_dir = Path(run_dir)
    # 1. Information of run for each cgroup 
    apps = pd.read_csv(run_dir / "run.csv")
    apps["duration"] = apps["end"] - apps["start"]
    # The application's own performance, from its log (see workload_performance; no column for a microbenchmark)
    perf = pd.DataFrame([workload_performance(run_dir / f"{name}.log") for name in apps["name"]], index=apps.index)
    apps = apps.join(perf)
    start = apps["start"].min()
    if not (run_dir / "trace.json").exists():  # --no-trace: only the durations
        return SimpleNamespace(apps=apps, start=start)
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

    return SimpleNamespace(apps=apps, start=start, seconds=finish(seconds), stats=finish(stats), hist=finish(hist))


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
