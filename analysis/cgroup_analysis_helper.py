import re
import sys
from pathlib import Path
from types import SimpleNamespace
import numpy as np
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
# Counters that only the runs recorded after 2026-12-11 have
NEW_COUNTERS = ["workingset_refault_anon", "workingset_restore_anon", "io_some_us", "io_full_us", "cpu_some_us",
                "cpu_full_us", "cpu_user_us", "cpu_system_us"]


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
    new = [c for c in NEW_COUNTERS if c in seconds.columns]
    seconds[COUNTERS + new] = seconds.groupby("cgroup_id")[COUNTERS + new].diff()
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



# A memcached run is left out when a memtier thread finished more than LATE_S seconds after the mean one
LATE_S = 2

# Name of a run folder of experiments/campaign.py: thread count, level (threads and together phases only), round
RUN_NAME = re.compile(r"(?:^|-)t(?P<threads>\d+)(?:-(?P<level>light|strong|none))?-.*?r(?P<round>\d+)$")


def load_runs(results):
    """Load every run of a campaign of experiments/campaign.py (e.g. "../results/campaign": <phase>/<run>/).

    Return two DataFrames:
      runs  one row per run and application:
              phase, run (folder name), app, threads, level, round
              limit        memory.max in % of the app's peak memory (highest memory.peak of its reference runs)
              budget       memory.zswap.max in % of memory.max
              status       ok, cut (stopped after 10x its reference duration), oom (OOM-killed), late (memcached only:
                           a memtier thread finished more than LATE_S after the mean one), or failed
              duration     s, of the whole run
              useful_s     s, of its useful part (see below)
              performance  the app's own measure (APPS[app]["perf"]: memcached requests/s, GAP s per trial,
                           DuckDB s of queries), only for status ok
              slowdown     how many times slower than the median of its reference runs at the same thread count
              memory_peak, memory_mean  highest memory.peak of its cgroup, and mean memory.current while it ran (bytes)
              saved_pct    how much less memory it used than in its reference runs at the same thread count (median
                           memory_mean), in % of theirs
              psi_some, psi_full  share of the time some / all of its threads waited for memory
              compress_count, decompress_count, compress_s, decompress_s  zswap operations on its pages and time in
                           them (eBPF), all threads
              sync_s       part of that time in its own threads (it waited for the operation)
              ratio        compression ratio of its pages in zswap (size before / after)
              zswap_out, zswap_in  pages stored in zswap and loaded from it, counted by the kernel (memory.stat). The
                           trace misses the loads of pages stored uncompressed, which are copied, not decompressed
              writeback    pages written back from zswap to the swap disk
              io_some, cpu_some  share of the time its threads lost waiting for I/O, for a CPU (PSI some)
              cpu_s, cpu_kernel_s  CPU time of its threads, all of it and in the kernel, s
              refault, restore  anonymous pages brought back, and those of them in active use before their eviction
                           (the last five only for the runs that recorded them, NaN otherwise)
              disk_out, disk_in  pages written to and read from the swap disk
      hist  latency histograms of each run and application: phase, run, app, operation, sync, min_ns, max_ns, count
    Rows only count the useful part of the run: the part that the performance measures (see workload_performance),
    of length useful_s. A counter (operations, PSI, pages) counts for the share of its second inside that part; a
    value read at an instant (memory.current, the zswap sizes) counts if read inside it. For a run that did not
    finish, rows count the whole run. duration and memory_peak still cover the whole run.
    late_s is set for memcached only (see workload_performance)."""
    rows, hists = [], []
    for run_dir in sorted(path.parent for path in Path(results).glob("*/*/run.csv")):
        name = RUN_NAME.search(run_dir.name)
        run = load_run(run_dir)
        for app in run.apps.itertuples():
            status = "cut" if app.timed_out else "oom" if app.oom_kills else "ok" if app.exit_code == 0 else "failed"
            if status == "ok" and getattr(app, "late_s", 0) > LATE_S:
                status = "late"  # one late client thread lowers memtier's throughput: not a measure of memcached
            setup, tail, useful = (getattr(app, key, float("nan")) for key in ("setup_s", "tail_s", "useful_s"))
            if status != "ok":
                start, end = app.start, app.end
            elif not pd.isna(setup):  # memcached
                start, end = app.start + setup, app.end - tail
            else:
                start, end = app.end - useful, app.end
            useful = end - start

            def window(df):
                """The rows of df for this application that overlap [start, end], with w, the share of their
                second (t - 1 to t) inside it."""
                if df.empty:
                    return df.assign(w=pd.Series(dtype=float))
                df = df[df["name"] == app.name]
                w = (np.minimum(df["t"], end) - np.maximum(df["t"] - 1, start)).clip(0, 1)
                return df.assign(w=w)[w > 0]

            seconds = window(run.seconds)
            stats = window(run.stats) if len(run.stats) else \
                pd.DataFrame(columns=["operation", "sync", "count", "total_ns", "w"])
            stats = stats.assign(count=stats["count"] * stats["w"], total_ns=stats["total_ns"] * stats["w"])
            weight = seconds["w"].sum()
            # Values read at time t, not summed over the second. The last second of the run is left out: the workload may
            # already be exiting and freeing its memory
            instants = seconds[seconds["t"].between(start, min(end, app.end - 1))]
            ns = stats.groupby("operation")["total_ns"].sum()
            row = {"phase": run_dir.parent.name, "run": run_dir.name, "app": app.name,
                   "threads": int(name["threads"]), "level": name["level"], "round": int(name["round"]),
                   "memory_max": pd.to_numeric(app.memory_max, errors="coerce"),
                   "zswap_max": pd.to_numeric(app.zswap_max, errors="coerce"), "memory_peak": app.memory_peak,
                   "status": status, "duration": app.duration, "useful_s": useful if status == "ok" else float("nan"),
                   "late_s": getattr(app, "late_s", float("nan")),
                   "memory_mean": instants["memory_current"].mean(),
                   "performance": getattr(app, APPS[app.name]["perf"][0], float("nan")) if status == "ok"
                   else float("nan"),
                   "psi_some": (seconds["psi_some_us"] * seconds["w"]).sum() / 1e6 / weight,
                   "psi_full": (seconds["psi_full_us"] * seconds["w"]).sum() / 1e6 / weight}
            # Only in the runs that recorded them (NEW_COUNTERS), else NaN
            recorded = lambda column: (seconds[column] * seconds["w"]).sum() if column in seconds else float("nan")
            row["io_some"], row["cpu_some"] = recorded("io_some_us") / 1e6 / weight, recorded("cpu_some_us") / 1e6 / weight
            row["cpu_s"] = (recorded("cpu_user_us") + recorded("cpu_system_us")) / 1e6
            row["cpu_kernel_s"] = recorded("cpu_system_us") / 1e6
            row["refault"], row["restore"] = recorded("workingset_refault_anon"), recorded("workingset_restore_anon")
            for operation in ("compress", "decompress"):
                row[f"{operation}_count"] = stats.loc[stats["operation"] == operation, "count"].sum()
                row[f"{operation}_s"] = ns.get(operation, 0) / 1e9
            row["sync_s"] = stats.loc[stats["sync"] == 1, "total_ns"].sum() / 1e9
            weighted = lambda column: (seconds[column] * seconds["w"]).sum()
            row["ratio"] = instants["zswapped"].sum() / instants["zswap"].sum() if instants["zswap"].sum() else float("nan")
            row["zswap_out"], row["zswap_in"] = weighted("zswpout"), weighted("zswpin")
            row["writeback"] = weighted("zswpwb")
            row["disk_out"], row["disk_in"] = weighted("pswpout"), weighted("pswpin")
            rows.append(row)
            if len(run.hist):
                hist = window(run.hist)
                hist = hist.assign(count=hist["count"] * hist["w"])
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
    memory = reference.groupby(["app", "threads"])["memory_mean"].median()
    memory = pd.Series(list(zip(runs["app"], runs["threads"])), index=runs.index).map(memory)
    runs["saved_pct"] = 100 * (1 - runs["memory_mean"] / memory)
    columns = ["phase", "run", "app", "threads", "level", "round", "limit", "budget", "status", "duration", "useful_s", "late_s",
               "performance", "slowdown", "memory_peak", "memory_mean", "saved_pct", "psi_some", "psi_full", "compress_count", "decompress_count",
               "compress_s", "decompress_s", "sync_s", "ratio", "zswap_out", "zswap_in", "writeback", "disk_out",
               "disk_in", "io_some", "cpu_some", "cpu_s", "cpu_kernel_s", "refault", "restore"]
    hist = pd.concat(hists, ignore_index=True)[["phase", "run", "app", "operation", "sync", "min_ns", "max_ns", "count"]]
    return runs[columns], hist


LEVELS = ["light", "middle", "strong"]


def at_levels(runs):
    """The runs of the curve phase that finished, at the three levels of each workload, with their level in a column:
    the 2nd, 3rd and 4th limits of its zone (APPS[app]["zone"])."""
    curve = runs[(runs["phase"] == "curve") & (runs["status"] == "ok")]
    parts = [curve[(curve["app"] == app) & (curve["limit"] == limit)].assign(level=level)
             for app in APPS for level, limit in zip(LEVELS, APPS[app]["zone"][1:4])]
    out = pd.concat(parts)
    out["level"] = pd.Categorical(out["level"], LEVELS, ordered=True)
    return out



def add_signals(runs):
    """Add to runs (from load_runs) the time each run lost and what the kernel and the trace measured meanwhile, over
    the useful part of the run:
      lost_pct   share of its time that the workload lost, 1 - 1/slowdown, in %
      psi_pct    PSI some: share of its threads' time lost waiting for memory, as the kernel counts it, in %
      zswap_pct  share of the time of its threads spent compressing and decompressing (trace, sync = 1), in %
      disk_k     pages read from the swap disk, in thousands per second
      back_k     pages brought back from zswap or from the swap disk, in thousands per second
      lost_us    time lost for each page brought back from zswap or from the swap disk, summed over its threads, in us
    and, for the runs that recorded them (NaN otherwise):
      io_pct, cpu_pct  I/O and CPU pressure (PSI some), in %
      busy_pct   share of the time of its threads spent on a CPU, in %
      kernel_pct share of that CPU time spent in the kernel, in %
      restore_pct  share of the pages brought back that were in active use before their eviction, in %"""
    lost = 1 - 1 / runs["slowdown"]
    useful = runs["useful_s"]
    return runs.assign(lost_pct=100 * lost, psi_pct=100 * runs["psi_some"],
                       zswap_pct=100 * runs["sync_s"] / (runs["threads"] * useful),
                       disk_k=runs["disk_in"] / useful / 1000,
                       back_k=(runs["zswap_in"] + runs["disk_in"]) / useful / 1000,
                       lost_us=1e6 * lost * runs["threads"] * useful
                       / (runs["zswap_in"] + runs["disk_in"]).replace(0, float("nan")),
                       io_pct=100 * runs["io_some"], cpu_pct=100 * runs["cpu_some"],
                       busy_pct=100 * runs["cpu_s"] / (runs["threads"] * useful),
                       kernel_pct=100 * runs["cpu_kernel_s"] / runs["cpu_s"],
                       restore_pct=100 * runs["restore"] / runs["refault"])


SUMMARY = ["slowdown", "performance", "saved_pct", "psi_pct", "ratio", "back_k", "lost_us"]


def summarize(runs, keys):
    """The median of the main measures (SUMMARY, with add_signals) over the runs that finished, grouped by keys, and
    finished, how many of the runs finished, as "finished/all"."""
    runs = add_signals(runs)
    groups = runs.groupby(keys, observed=True)
    table = runs[runs["status"] == "ok"].groupby(keys, observed=True)[SUMMARY].median()
    finished = groups["status"].apply(lambda s: f"{(s == 'ok').sum()}/{len(s)}")
    return table.reindex(finished.index).assign(finished=finished)

def gap_trials(results):
    """Split each GAP run of the together phase of a campaign (e.g. "../results/campaign") into the trials that ended
    before the other workloads finished, and those that started after. Return one row per run with threads, level,
    round, with_others_s and alone_s (mean time of a trial in each group, s), and their ratio."""
    rows = []
    for run_dir in sorted(Path(results, "together").glob("*/")):
        apps = pd.read_csv(run_dir / "run.csv").set_index("name")
        trials = [float(t) for t in re.findall(r"Trial Time:\s+([\d.]+)", (run_dir / "gap.log").read_text())]
        others = apps.drop(index="gap")["end"].max()
        ends = apps.loc["gap", "end"] - np.cumsum(trials[::-1])[::-1] + trials  # the trials run back to back
        name = RUN_NAME.search(run_dir.name)
        with_others = [t for t, end in zip(trials, ends) if end <= others]
        alone = [t for t, end in zip(trials, ends) if end - t >= others]
        rows.append(dict(threads=int(name["threads"]), level=name["level"], round=int(name["round"]),
                         with_others_s=np.mean(with_others) if with_others else np.nan,
                         alone_s=np.mean(alone) if alone else np.nan))
    table = pd.DataFrame(rows)
    return table.assign(ratio=table["with_others_s"] / table["alone_s"])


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
