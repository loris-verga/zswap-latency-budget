"""Harness: run one or more applications at the same time, each in its own cgroup with its own limits,
and record one eBPF trace and the metrics. 

Usage:
    sudo python3 run_apps.py <results folder> [--no-trace] [--pool-percent P]
                                --app <name> <workload> <memory.max> <memory.zswap.max> [--app ...]

  results folder   path of the folder where to store result files (relative to the results folder next to experiments/, ~/results in the VM; ex overhead/attempt1)
  --no-trace       run without the eBPF trace, to measure the tracing overhead
  --pool-percent   zswap's pool limit (% of RAM) for the whole VM 
  --timeout        stop a workload (and every process it started) still running after this many seconds
  --app            one application: the name of its cgroup, the command that runs it (an executable, relative to the current
                   folder, with its arguments in the same quoted string, ex: workloads/mock_application.py or
                   "$HOME/workloads/gapbs/pr -f $HOME/workloads/kron24.sg -n 10"),
                   its memory limit and its zswap budget,
                   Repeat --app to run several applications together.

Writes to ~/results/<results folder>/:
  trace.json      the raw bpftrace -f json output
  metrics.csv     what the kernel itself counts for each cgroup: memory used, zswap's size and pages stored, loaded
                  and written back, and memory pressure (PSI)
  bpf_progs.json  The kernel's counters about the trace's own probes (read with bpftool),
                  to check that no event was dropped and to measure the time spent inside the probes. (Used for validation and tracing)
  cgroups.csv     cgroup id -> name, to name the ids of the trace
  run.csv         one row per application: its limits, whether it was traced, the zswap pool limit, the start and end of its
                  workload, its exit code, how many of its processes an OOM killer killed, the highest memory it used
                  (memory.peak, bytes), and whether --timeout stopped it
  <name>.log      what each workload printed
"""
import argparse
import csv
import glob
import os
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from bpftrace_process import start_bpftrace, stop_bpftrace
from zswap_metrics import STAT_FIELDS, parse_trace, read_cgroup

EXPERIMENTS = Path(__file__).resolve().parent
CGROUPS = Path("/sys/fs/cgroup")
POOL_PERCENT = Path("/sys/module/zswap/parameters/max_pool_percent")
METRIC_FIELDS = ["t", "cgroup_id", "memory_current", "swap_current", *STAT_FIELDS, "psi_some_us", "psi_full_us"]
RUN_FIELDS = ["name", "memory_max", "zswap_max", "traced", "max_pool_percent", "start", "end", "exit_code", "oom_kills",
              "memory_peak", "timed_out"]


def parse_args():
    """ Parse the arguments and return a tuple containing an argparse and the list of dict containing the arguments for each app"""
    parser = argparse.ArgumentParser(description="Run applications in their own cgroups and record zswap.")
    parser.add_argument("folder", help="results folder, under ~/results/")
    parser.add_argument("--no-trace", action="store_true", help="run without the eBPF trace")
    parser.add_argument("--pool-percent", type=int, help="zswap's pool limit (%% of RAM) for this run only")
    parser.add_argument("--timeout", type=float, help="stop a workload still running after this many seconds")
    parser.add_argument("--app", nargs=4, action="append", required=True,
                        metavar=("NAME", "WORKLOAD", "MEMORY_MAX", "ZSWAP_MAX"))
    args = parser.parse_args()

    apps = []
    for name, workload, memory_max, zswap_max in args.app:
        # The command and its arguments, as a shell would split them; the executable is made absolute from the current
        # folder, without following symbolic links (a virtual environment's python is a link to the system's python,
        # which does not have the environment's packages)
        command = shlex.split(workload)
        command[0] = os.path.abspath(command[0])
        if not os.access(command[0], os.X_OK):
            parser.error(f"{command[0]} is not executable")
        if name in [app["name"] for app in apps]:
            parser.error(f"two applications are named {name}")
        apps.append({"name": name, "command": command, "memory_max": memory_max, "zswap_max": zswap_max,
                     "cgroup": CGROUPS / name})
    return args, apps


def copy_lines(lines, file):
    """Write each line to file (lines is an iterator)"""
    for line in lines:
        file.write(line)
        yield line


def start_recording(out, apps):
    """Start bpftrace (one process), and a thread that copies its output to trace.json and, at each tick, writes one row per
    cgroup to metrics.csv.
    Return (bpftrace, thread, first_tick)

    First_tick is set once the first rows are
    written, a reference reading taken before any workload starts."""

    # Launch bpftrace process
    bpftrace = start_bpftrace()

    # Create the boolean flag "the first tick has happenened", which is defaulted to false
    first_tick = threading.Event()

    def record():
        """Run by the thread until bpftrace stops: fill trace.json and metrics.csv."""
        # open in write mode trace.json and metrics.csv
        with open(out / "trace.json", "w") as trace, open(out / "metrics.csv", "w", newline="") as metrics_file:
            metrics = csv.DictWriter(metrics_file, fieldnames=METRIC_FIELDS)
            metrics.writeheader()

            # One iteration per second (a "tick"), until bpftrace exits. copy_lines saves each line of bpftrace
            # to trace.json as it passes. We only read t, in order to synchronize the measures with the ones of 
            # ebpf. The stats and histogram (output of parse_trace) are ignored here. 
            for t, _, _ in parse_trace(copy_lines(bpftrace.stdout, file=trace)):
                # Read the kernel's counters of each cgroup now, with the same t as the trace,
                # so that the analysis can join the two files on t
                for app in apps:
                    metrics.writerow({"t": t, **read_cgroup(app["cgroup"])})

                # Tell the main thread that the first reading is written (no effect after the first time)
                first_tick.set() # flag first_tick becomes true

    # Run the function record on the second thread
    thread = threading.Thread(target=record)
    thread.start()

    return bpftrace, thread, first_tick


def wait_first_tick(bpftrace, first_tick):
    """Wait until the recording has its reference reading. Stop if bpftrace exits first (e.g. the script does not
    compile: its error is printed above) or after 60 s.
    The analysis turns the cumulative counters into per-second values by subtracting the previous reading,
    so the first reading of the trace and of memory.stat is only a starting point. Starting the workloads after it
    ensures that no operation happens before that starting point, so none is lost."""
    deadline = time.monotonic() + 60
    while not first_tick.wait(0.2):
        if bpftrace.poll() is not None:
            sys.exit("bpftrace stopped before its first tick")
        if time.monotonic() > deadline:
            sys.exit("no tick from bpftrace after 60 s")


def run_workloads(apps, out, timeout=None):
    """Start all the workloads at once, each in its own cgroup, and wait until they have all ended, or stop a workload
    still running after timeout seconds (and every process it started).
    Return {name: (start, end, exit code, timed out)}, with start and end on the same clock as the trace
    (CLOCK_MONOTONIC)."""
    results = {}

    def run(app):
        with open(out / f"{app['name']}.log", "w") as log:
            start = time.monotonic()
            # The shell moves itself into the cgroup (writing 0 to cgroup.procs moves the writing process),
            # then becomes the workload (shift drops the cgroup from the arguments, leaving the command),
            # so the workload and everything it starts are in the cgroup
            workload = subprocess.Popen(["sh", "-c", 'echo 0 > "$1/cgroup.procs" && shift && exec "$@"',
                                         "sh", app["cgroup"], *app["command"]],
                                        stdout=log, stderr=subprocess.STDOUT,
                                        start_new_session=True)  # its own process group, to stop it whole
            timed_out = False
            try:
                status = workload.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                # SIGTERM to the workload's process group: the workload and every process it started
                # (memcached.sh: memcached and the memtier client)
                timed_out = True
                try:
                    os.killpg(workload.pid, signal.SIGTERM)
                except ProcessLookupError:  # it ended just now
                    pass
                status = workload.wait()
            # The thread which launched the app waits for the app to terminate to note the end timestamp
            results[app["name"]] = (start, time.monotonic(), status, timed_out)

    threads = [threading.Thread(target=run, args=(app,)) for app in apps]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return results


def save_bpf_progs(path):
    """Save what the kernel counts about the trace's own BPF programs (one per probe of trace.bt), listed by bpftool."""
    bpftools = sorted(glob.glob("/usr/lib/linux-tools-*/bpftool"))
    if not bpftools:
        print("warning: bpftool not found, no bpf_progs.json", file=sys.stderr)
        return
    with open(path, "w") as file:
        subprocess.run([bpftools[-1], "prog", "show", "--json"], stdout=file, check=True)


def save_cgroup_names(path):
    """cgroup id (the inode of its folder, the id bpftrace uses) -> name; the root cgroup has an empty name."""
    with open(path, "w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["cgroup_id", "name"])
        for folder, _, _ in os.walk(CGROUPS):
            # The inode number of the cgroup folder is the cgroup id 
            writer.writerow([os.stat(folder).st_ino, "" if folder == str(CGROUPS) else os.path.relpath(folder, CGROUPS)])


def oom_kills(cgroup):
    """memory.events oom_kill: processes of the cgroup killed by any OOM killer (the cgroup's or the whole VM's)."""
    with open(cgroup / "memory.events") as file:
        return int(dict(line.split() for line in file)["oom_kill"])


def memory_peak(cgroup):
    """memory.peak: the highest memory.current of the cgroup since it was created (bytes). It counts the same memory as
    memory.current, the compressed pages in zswap included."""
    return int((cgroup / "memory.peak").read_text())


def main():
    args, apps = parse_args()
    if os.geteuid() != 0:
        sys.exit("run it as root: sudo python3 run_apps.py ...")

    # 1. Create a result folder specifically for this experiment. If the folder already exists, it clears it first. 

    # The results folder is next to experiments/ (~/results in the VM)
    out = EXPERIMENTS.parent / "results" / args.folder
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)

    # 2. Create one cgroup for each app and set memory.max and memory.zswap.max for each cgroup
    for app in apps:
        if app["cgroup"].exists():
            app["cgroup"].rmdir()  # fails if a process is still inside: stop it first
        app["cgroup"].mkdir()
        (app["cgroup"] / "memory.max").write_text(app["memory_max"])
        (app["cgroup"] / "memory.zswap.max").write_text(app["zswap_max"])

    

    initial_zswap_pool_size = POOL_PERCENT.read_text().strip()
    bpftrace = None
    try:

        # 3. Modify the zswap pool size (only used for validation of tracing)
        if args.pool_percent is not None:
            POOL_PERCENT.write_text(str(args.pool_percent))

        # 3. Start the recording and wait for first tick flag to become true 
        if not args.no_trace:
            bpftrace, recorder, first_tick = start_recording(out, apps)
            wait_first_tick(bpftrace, first_tick)

        # 4. Run the workloads; then, while the cgroups exist and bpftrace still runs, save what needs them
        times = run_workloads(apps, out, args.timeout)
        save_cgroup_names(out / "cgroups.csv")
        if bpftrace is not None:
            # The kernel's counters about the probes themselves
            save_bpf_progs(out / "bpf_progs.json")

        # 5. Save information of run of each applications to run.csv 
        with open(out / "run.csv", "w", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=RUN_FIELDS)
            writer.writeheader()
            for app in apps:
                start, end, status, timed_out = times[app["name"]]
                kills = oom_kills(app["cgroup"])
                writer.writerow({"name": app["name"], "memory_max": app["memory_max"], "zswap_max": app["zswap_max"],
                                 "traced": not args.no_trace, "max_pool_percent": args.pool_percent or initial_zswap_pool_size,
                                 "start": start, "end": end, "exit_code": status, "oom_kills": kills,
                                 "memory_peak": memory_peak(app["cgroup"]), "timed_out": timed_out})
                print(f"{app['name']} ({app['memory_max']}, zswap {app['zswap_max']}{', no trace' if args.no_trace else ''}) took "
                      f"{end - start:.2f} s, exit code {status}, OOM kills {kills}")
                if kills:
                    print(f"warning: the OOM killer killed {kills} process(es) of {app['name']}", file=sys.stderr)
                if timed_out:
                    print(f"warning: {app['name']} was stopped after {args.timeout:g} s (--timeout)", file=sys.stderr)
    finally:
        # Stop the recording: bpftrace prints its maps one last time, and the recorder thread writes them
        if bpftrace is not None:
            stop_bpftrace(bpftrace)
            recorder.join()
        POOL_PERCENT.write_text(initial_zswap_pool_size) # restore original pool size 
        for app in apps:
            try:
                app["cgroup"].rmdir() # remove the cgroups 
            except OSError as error:
                print(f"warning: cannot remove {app['cgroup']}: {error}", file=sys.stderr)

    if bpftrace is not None and bpftrace.returncode != 0:
        sys.exit(f"bpftrace exited with code {bpftrace.returncode}")
    print(f"results in {out}")


if __name__ == "__main__":
    main()
