"""Mock controller:
Shows how a controller reads the zswap measurements live and sets the zswap budgets.

Usage (in the VM, while a workload runs in the cgroups to watch): 
    sudo python3 experiments/mock_controller.py /sys/fs/cgroup/test [/sys/fs/cgroup/other ...]

Stop it with Ctrl-C.

Every second, for each cgroup, it prints what eBPF measured (zswap operations and their total time)
next to what the kernel counted over the same second (memory.stat counters, PSI), then writes the budget
the decision returned to memory.zswap.max.
"""

import signal
import sys
from collections import defaultdict
from pathlib import Path

from bpftrace_process import start_bpftrace, stop_bpftrace
from zswap_metrics import parse_trace, read_cgroup


def measure(ebpf, before, now, budget):
    """What happened in one cgroup since the previous tick, and its zswap budget now.
    A tick is one second (interval:s:1 in trace.bt), so these values are also rates per second."""
    cgroup_id = now["cgroup_id"]
    number_compress_operations, total_time_compression_ns = ebpf[cgroup_id, "compress"]
    number_decompress_operations, total_time_decompression_ns = ebpf[cgroup_id, "decompress"]
    return {
        "compress_ops": number_compress_operations,  # eBPF
        "compress_ms": total_time_compression_ns / 1e6,
        "decompress_ops": number_decompress_operations,
        "decompress_ms": total_time_decompression_ns / 1e6,
        "zswpout": now["zswpout"] - before["zswpout"],  # number of pages leaving RAM to enter zswap for this cgroup in the last second 
        "zswpin_zswpwb": now["zswpin"] + now["zswpwb"] - before["zswpin"] - before["zswpwb"],  # The number of pages that left the zswap. 
        "psi_some_ms": (now["psi_some_us"] - before["psi_some_us"]) / 1e3, # Time of which tasks of the cgroup were stalled waiting for memory
        "budget": budget,  # memory.zswap.max now: bytes, or "max" for no budget
    }


def report(t, name, m, budget):
    """Print one line: eBPF measurements next to the kernel counters, and the budget."""
    print(
        f"t={t:9.1f}  {name:<12}"
        f"  eBPF: compress {m['compress_ops']:>7.0f} ops/s {m['compress_ms']:6.1f} ms/s,"
        f" decompress {m['decompress_ops']:>7.0f} ops/s {m['decompress_ms']:6.1f} ms/s"
        f"  | kernel: zswpout {m['zswpout']:>7.0f}/s, zswpin+zswpwb {m['zswpin_zswpwb']:>7.0f}/s,"
        f" psi some {m['psi_some_ms']:6.1f} ms/s  | budget {budget}",
        flush=True,
    )


def decide(measures):
    """The decision of a controller: from the last second's measures of each cgroup (which include its current
    budget), return the new zswap budget of each cgroup (bytes, or "max" for no budget)."""

    new_budgets = {}
    for path, m in measures.items():  # each cgroup measured this second
        # For the mock, we keep the current value
        new_budgets[path] = m["budget"]
    return new_budgets


def read_budget(path):
    """The zswap budget of a cgroup: memory.zswap.max, in bytes or "max"."""
    return Path(path, "memory.zswap.max").read_text().strip()


def write_budget(path, budget):
    """Set the zswap budget of a cgroup."""
    Path(path, "memory.zswap.max").write_text(str(budget))


def main(cgroup_folders_path):
    # 1. Launch bpftrace tracing
    bpftrace = start_bpftrace()

    previous = {}  # cgroup_folder_path -> read_cgroup() at the previous tick
    try:
        # One iteration per second: t is its timestamp, stats the eBPF rows of that second (see parse_trace)
        for t, stats, _ in parse_trace(bpftrace.stdout):

            # 2. Sum the second's number of compression/decompression operations and their total latency

            # We use a default dict, because when on zswap operation were performed in the last second, the ebpf row for
            # the cgroup is missing. It will still return zero instead of an error in this case of missing key. 

            ebpf = defaultdict(lambda: [0, 0])  # (cgroup_id, operation) -> [count, total_ns] of this second
            for row in stats:
                # The key leaves out sync, so the rows of sync = 0 and sync = 1 land on the same counters
                # (compression/decompression operations done in foreground and background are aggregated)
                key = (row["cgroup_id"], row["operation"])  # e.g. (10802, "compress")
                counters = ebpf[key]  # [count, total_ns], [0, 0] the first time this key is seen
                # Add this row's number of operations to the count
                counters[0] = counters[0] + row["count"]
                # Add this row's total time (ns) of those operations to the total time
                counters[1] = counters[1] + row["total_ns"]

            # 3. Measure each cgroup, decide, write the budgets
            measures = {}
            for cgroup_path in cgroup_folders_path:
                try:
                    now = read_cgroup(cgroup_path)
                    budget = read_budget(cgroup_path)
                except FileNotFoundError:
                    print(f"t={t:9.1f}  {cgroup_path}: no such cgroup", flush=True)
                    # we forget the previous measurement because we need previous to be None to signal that it 
                    # is the first time we see a cgroup.
                    previous.pop(cgroup_path, None) 
                    continue
                if cgroup_path in previous:  # the first reading of a cgroup is only the reference: no measure
                    measures[cgroup_path] = measure(ebpf, previous[cgroup_path], now, budget)
                previous[cgroup_path] = now

            # New budget of each cgroup measured this second
            new_budgets = decide(measures)

            for cgroup_path, budget in new_budgets.items():
                # Write budget in cgroup folders
                write_budget(cgroup_path, budget)
                # Print the update
                report(t, Path(cgroup_path).name, measures[cgroup_path], budget)

    except KeyboardInterrupt:
        pass
    finally:
        # Ctrl-C in the terminal already reaches bpftrace; this covers the other ways out
        exit_code = stop_bpftrace(bpftrace)
    if exit_code not in (0, -signal.SIGINT):
        sys.exit(f"bpftrace exited with code {exit_code}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1:])
