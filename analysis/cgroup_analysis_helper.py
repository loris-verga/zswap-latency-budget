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


# Columns of metrics.csv that only grow (counters)
COUNTERS = ["zswpin", "zswpout", "zswpwb", "pswpin", "pswpout", "psi_some_us", "psi_full_us"]


def load_run(run_dir):
    """Load a results folder written by experiments/run_apps.py (e.g. "../results/validation/750M").

    Return an object with:
      .apps     one row per application (run.csv): name, memory_max, zswap_max, traced, max_pool_percent,
                start, end, exit_code, oom_kills, and duration (s) of its workload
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
    """Validation: run.seconds with, per second and per watched cgroup, the eBPF counts minus the kernel's counts
    of the same second, in three more columns.
    Both differences should stay near 0 (only timing noise, eBPF and the cgroup files are read a few ms apart):
      zswpin_zswpwb   = zswpin + zswpwb
      compress_diff   = compress_count - zswpout            (a page stored in zswap = one compression;
                        a compression whose page is then rejected counts for eBPF but not for zswpout)
      decompress_diff = decompress_count - (zswpin + zswpwb) (zswap decompresses a page to load it or to write it back)"""
    s = run.seconds
    return s.assign(zswpin_zswpwb=s["zswpin"] + s["zswpwb"],
                    compress_diff=s["compress_count"] - s["zswpout"],
                    decompress_diff=s["decompress_count"] - s["zswpin"] - s["zswpwb"])


def ops_by_cgroup(run):
    """Totals over the run per cgroup, operation and sync (1 = the application's own thread, 0 = a thread working for it):
    number of operations, total time and average time per operation."""
    totals = run.stats.groupby(["name", "operation", "sync"], as_index=False)[["count", "total_ns"]].sum()
    totals["average_ns"] = totals["total_ns"] / totals["count"]
    return totals


def load_bpf_progs(run_dir):
    """The counters of the trace's BPF programs at the end of a run (bpf_progs.json, written by run_apps.py):
    one row per program with id, type, name, recursion_misses (events the program dropped because it was already
    running on the CPU; should be 0 or negligible), run_cnt and run_time_ns (number of runs and total time, only
    counted when kernel.bpf_stats_enabled = 1, see experiments/overhead.sh).
    bpftool omits a counter when it is 0 or not counted: those become 0. Only the program types bpftrace uses here
    are kept: tracing (kfunc/kretfunc) and perf_event (interval:s:1)."""
    progs = pd.read_json(Path(run_dir) / "bpf_progs.json")
    progs = progs[progs["type"].isin(["tracing", "perf_event"])].copy()
    for counter in ["recursion_misses", "run_cnt", "run_time_ns"]:
        progs[counter] = progs[counter].fillna(0).astype(int) if counter in progs else 0
    return progs[["id", "type", "name", "recursion_misses", "run_cnt", "run_time_ns"]].reset_index(drop=True)
