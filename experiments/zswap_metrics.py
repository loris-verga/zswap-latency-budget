"""Read the measurements: the eBPF trace (parse_trace), the kernel's cgroup files (read_cgroup), and the
applications' own performance in their logs (workload_performance)."""
import json
import os
import re
from pathlib import Path


def parse_trace(lines):
    """Read the bpftrace -f json output of a trace.bt script, one JSON object per line,
    from a file (offline) or from the stdout pipe of a running bpftrace (live).

    Yield (t, stats, hist) once per second, when the second is complete (also if it had no zswap activity:
    the two lists are then empty):
      t      seconds, CLOCK_MONOTONIC
      stats  list of rows, one per cgroup: t, operation, cgroup_id, sync, count, total_ns, average_ns
      hist   list of rows, one per bucket: t, operation, cgroup_id, sync, min_ns, max_ns, count
    The maps bpftrace prints are cumulative since the start (trace.bt never clears them, see why there):
    each row is the difference with the previous print, so the values are those of that second only,
    and a key or bucket gets a row only for the seconds where it changed.
    t is the timestamp printed just after the maps of each second, so the rows of a second are held until it arrives.
    Map keys are "owner,sync" (see trace.bt)."""
    previous = {}  # value printed the second before, per (map, key, field or bucket), to take the difference
    stats, hist = [], []  # rows of the current second, waiting for its timestamp
    for line in lines:
        if not line.strip():
            continue
        event = json.loads(line)
        kind = event["type"]
        if kind == "printf": # kind == print => mark the end of one second => we yield the row with all data columns 
            t = int(event["data"]) / 1e9
            for row in stats + hist:
                row["t"] = t
            yield t, stats, hist
            stats, hist = [], []
            continue
        if kind not in ("stats", "hist"): # skip the "attached probes prints of trace.bt"
            continue
        for name, per_key in event["data"].items():
            operation = name.removeprefix("@").removesuffix("_ns") # map is @compress_ns, we transform it to "compress"
            for key, value in per_key.items():
                cgroup_id, sync = key.split(",")
                row = {"operation": operation, "cgroup_id": int(cgroup_id), "sync": int(sync)}
                if kind == "stats":

                    # 1. Processing of the raw counts: number of compress/decompress operations / total latencies of operations in the last second
                    # / average latency per operation in the last second 

                    count = value["count"] - previous.get((name, key, "count"), 0)
                    total = value["total"] - previous.get((name, key, "total"), 0)
                    previous[name, key, "count"] = value["count"]
                    previous[name, key, "total"] = value["total"]
                    if count: # check that count is non-zero for the division 
                        stats.append(row | {
                            "count": count,
                            "total_ns": total,
                            "average_ns": total / count,
                        })
                else:
                    # 2. processing the histogram of latencies 
                    for bucket in value:
                        # The histogram of bpftrace is cumulative. 
                        # To get the histogram of the last second we substract the previous value to the current value 
                        min_ns = bucket.get("min", 0)
                        count = bucket["count"] - previous.get((name, key, min_ns), 0)
                        previous[name, key, min_ns] = bucket["count"]
                        if count:
                            hist.append(row | {
                                "min_ns": min_ns,
                                "max_ns": bucket["max"] + 1, # + 1 to have a strict upperbound 
                                "count": count,
                            })

# Fields of memory.stat kept by read_cgroup: zswap, and swap-device activity (pages)
STAT_FIELDS = ["zswap", "zswapped", "zswpin", "zswpout", "zswpwb", "pswpin", "pswpout",
               "workingset_refault_anon", "workingset_restore_anon"]

def read_cgroup(path):
    """Read the memory files of one cgroup (e.g. /sys/fs/cgroup/test) now and return a dict:
      cgroup_id        inode of the cgroup directory, the id the eBPF trace uses
      memory_current   bytes of RAM used (memory.current)
      zswap, zswapped  compressed and original bytes stored in zswap (memory.stat)
      zswpin, zswpout, zswpwb   pages loaded, stored, written back since the cgroup was created (memory.stat)
      psi_some_us, psi_full_us  total time (µs) some / all of its tasks were stalled on memory (memory.pressure)
      io_some_us, io_full_us, cpu_some_us, cpu_full_us   the same for I/O and CPU (io.pressure, cpu.pressure)
      cpu_user_us, cpu_system_us   CPU time of its tasks in user and kernel mode (cpu.stat)
      workingset_refault_anon, workingset_restore_anon   anonymous pages brought back after their eviction, and
                       those of them that were in active use before it: only these count in memory PSI (memory.stat)
      memory_current   bytes of RAM used (memory.current)
      swap_current     bytes of swap space in use, zswap-held pages included (memory.swap.current)
      pswpin, pswpout  pages read from / written to the swap disk (memory.stat)
    Counters only grow: the rate over an interval is the difference between two reads."""
    row = {"cgroup_id": os.stat(path).st_ino}

    with open(f"{path}/memory.current") as f:
        row["memory_current"] = int(f.read())
    with open(f"{path}/memory.swap.current") as f:
        row["swap_current"] = int(f.read())

    # memory.stat: one "name value" pair per line
    with open(f"{path}/memory.stat") as f:
        stat = dict(line.split() for line in f)
    for field in STAT_FIELDS:
        row[field] = int(stat[field])

    # <resource>.pressure: "some avg10=0.00 avg60=0.00 avg300=0.00 total=123", then the same for "full"
    for resource, prefix in (("memory", "psi"), ("io", "io"), ("cpu", "cpu")):
        with open(f"{path}/{resource}.pressure") as f:
            for line in f:
                kind, *values = line.split()
                row[f"{prefix}_{kind}_us"] = int(values[-1].removeprefix("total="))

    with open(f"{path}/cpu.stat") as f:
        cpu = dict(line.split() for line in f)
    row["cpu_user_us"], row["cpu_system_us"] = int(cpu["user_usec"]), int(cpu["system_usec"])

    return row


def workload_performance(log_path):
    """The performance of one application, read from its log (<name>.log), as a dict:
      memcached  ops_per_s, avg_ms, p50_ms, p99_ms, p999_ms of the run phase (memtier's last "Totals" line)
      GAP        trial_s, the mean time of one trial ("Average Time")
      DuckDB     queries_s, the time of the queries ("queries:" line)
    and the part of the run that the performance measures: useful_s, its duration (the trials of GAP, the queries of
    DuckDB), which ends the run. For memcached, the part is the run phase of memtier instead: it starts setup_s after
    the run (the server's start and memtier's load phase, its first "Wall time", plus 0.5 s) and ends tail_s = 1 s
    before it (memcached.sh then stops the server). late_s is how much later than its mean thread the last memtier
    thread finished: one late client thread lowers the measured throughput.
    Empty for the microbenchmarks: their duration in run.csv is their performance."""
    if not Path(log_path).exists():
        return {}
    text = Path(log_path).read_text(errors="replace").replace("\r", "\n")  # memtier redraws its progress line with \r
    totals = re.findall(r"^Totals\s+(.+)$", text, re.MULTILINE)
    if totals:
        # Columns: Ops/sec Hits/sec Misses/sec Avg.Latency p50 p99 p99.9 KB/sec (latencies in ms)
        ops, _, _, avg, p50, p99, p999, _ = (float(x) for x in totals[-1].split())
        requests = int(re.findall(r"(\d+) ops,", text)[-1])  # the last progress line of the run phase
        walls = [float(w) for w in re.findall(r"Wall time:\s+([\d.]+)s", text)]
        return {"ops_per_s": ops, "avg_ms": avg, "p50_ms": p50, "p99_ms": p99, "p999_ms": p999,
                "setup_s": walls[0] + 0.5, "tail_s": 1.0, "late_s": walls[-1] - requests / ops}
    gap = re.search(r"^Average Time:\s+([\d.]+)", text, re.MULTILINE)
    if gap:
        trials = [float(t) for t in re.findall(r"^Trial Time:\s+([\d.]+)", text, re.MULTILINE)]
        return {"trial_s": float(gap.group(1)), "useful_s": sum(trials)}
    duck = re.search(r"^queries: ([\d.]+) s", text, re.MULTILINE)
    if duck:
        return {"queries_s": float(duck.group(1)), "useful_s": float(duck.group(1))}
    return {}
