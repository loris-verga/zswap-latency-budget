"""Harness: run one or more applications at the same time, each in its own cgroup with its own limits,
and record one eBPF trace and the metrics. 

Usage:
    sudo python3 run_apps.py <results folder> [--no-trace] [--pool-percent P] [--controller="OPTIONS"]
                                --app <name> <workload> <memory.max> <memory.zswap.max> [--app ...]

  results folder   where to store the result files, under the results/ folder next to experiments/ (ex: overhead/r1)
  --no-trace       run without the eBPF trace, to measure the tracing overhead
  --pool-percent   zswap's pool limit (% of RAM) for the whole machine, for this run only
  --timeout        stop a workload (and every process it started) still running after this many seconds
  --controller     run controller.py on the applications' cgroups during the run, with these options ("" for its
                   defaults). Write it with "=": --controller="--target-slowdown 0.1"
  --app            one application: the name of its cgroup, the command that runs it (an executable relative to the
                   current folder, with its arguments in the same quoted string, ex: workloads/mock_application.py or
                   "$HOME/workloads/gapbs/pr -f $HOME/workloads/kron23.sg -n 20"), its memory limit and its zswap
                   budget. Repeat --app to run several applications together.

Writes to results/<results folder>/, next to experiments/:
  trace.json      the raw bpftrace -f json output
  metrics.csv     what the kernel itself counts for each cgroup: memory used, zswap's size and pages stored, loaded
                  and written back, and memory pressure (PSI)
  bpf_progs.json  the kernel's counters about the trace's own probes (bpftool): events dropped, time spent in them
  cgroups.csv     cgroup id -> name, to name the ids of the trace
  run.csv         one row per application: its limits, whether it was traced, the zswap pool limit, the start and end of its
                  workload, its exit code, how many of its processes an OOM killer killed, the highest memory it used
                  (memory.peak) and whether --timeout stopped it
  <name>.log      what each workload printed
  controller.csv, controller.csv.json, controller.log
                  with --controller: its decisions, the settings it used, what it printed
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
METRIC_FIELDS = ["t", "cgroup_id", "memory_current", "swap_current", *STAT_FIELDS, "psi_some_us", "psi_full_us",
                 "io_some_us", "io_full_us", "cpu_some_us", "cpu_full_us", "cpu_user_us", "cpu_system_us"]
RUN_FIELDS = ["name", "memory_max", "zswap_max", "traced", "max_pool_percent", "start", "end", "exit_code", "oom_kills",
              "memory_peak", "timed_out"]


def parse_args():
    """Parse the arguments: return (args, apps), apps being one dict per --app."""
    parser = argparse.ArgumentParser(description="Run applications in their own cgroups and record zswap.")
    parser.add_argument("folder", help="results folder, under results/")
    parser.add_argument("--no-trace", action="store_true", help="run without the eBPF trace")
    parser.add_argument("--pool-percent", type=int, help="zswap's pool limit (%% of RAM) for this run only")
    parser.add_argument("--timeout", type=float, help="stop a workload still running after this many seconds")
    parser.add_argument("--controller", metavar="OPTIONS", help="run controller.py with these options")
    parser.add_argument("--app", nargs=4, action="append", required=True,
                        metavar=("NAME", "WORKLOAD", "MEMORY_MAX", "ZSWAP_MAX"))
    args = parser.parse_args()

    apps = []
    for name, workload, memory_max, zswap_max in args.app:
        # The command split as a shell would; the executable made absolute without following links (a virtual
        # environment's python is a link to the system's python, which does not have the environment's packages)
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
    bpftrace = start_bpftrace()
    first_tick = threading.Event()

    def record():
        """Run by the thread until bpftrace stops: fill trace.json and metrics.csv."""
        with open(out / "trace.json", "w") as trace, open(out / "metrics.csv", "w", newline="") as metrics_file:
            metrics = csv.DictWriter(metrics_file, fieldnames=METRIC_FIELDS)
            metrics.writeheader()

            # One iteration per second (a tick) until bpftrace exits; copy_lines saves bpftrace's output to
            # trace.json as it passes. Only t is used here, to align metrics.csv with the trace
            for t, _, _ in parse_trace(copy_lines(bpftrace.stdout, file=trace)):
                # Read the kernel's counters of each cgroup now, with the same t as the trace,
                # so that the analysis can join the two files on t
                for app in apps:
                    metrics.writerow({"t": t, **read_cgroup(app["cgroup"])})

                first_tick.set()  # the first reading is written (no effect after the first time)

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
    """Start all the workloads at once, each in its own cgroup, and wait until they have all ended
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
                # SIGTERM to its process group: the workload and every process it started
                timed_out = True
                try:
                    os.killpg(workload.pid, signal.SIGTERM)
                except ProcessLookupError:  # it ended just now
                    pass
                status = workload.wait()
            results[app["name"]] = (start, time.monotonic(), status, timed_out)

    threads = [threading.Thread(target=run, args=(app,)) for app in apps]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return results


def start_controller(out, apps, options):
    """Start controller.py on the applications' cgroups and wait until it runs. Return its process."""
    log = out / "controller.csv"
    with open(out / "controller.log", "w") as output:
        controller = subprocess.Popen(
            [sys.executable, str(EXPERIMENTS / "controller.py"), *[str(app["cgroup"]) for app in apps],
             *shlex.split(options), "--log", str(log)],
            stdout=output, stderr=subprocess.STDOUT,
            start_new_session=True)  # Ctrl-C reaches the harness only, which then stops the controller
    # A bad option stops it at once: no workload must run without it. The CSV appears when its settings are accepted
    deadline = time.monotonic() + 10
    while controller.poll() is None and not log.exists() and time.monotonic() < deadline:
        time.sleep(0.1)
    if controller.poll() is not None or not log.exists():
        stop_controller(controller)
        sys.exit(f"the controller did not start:\n{(out / 'controller.log').read_text()}")
    return controller


def stop_controller(controller):
    """Stop the controller (if it still runs): it gives each cgroup its initial memory.high back."""
    if controller.poll() is None:
        controller.terminate()
        try:
            controller.wait(timeout=30)
        except subprocess.TimeoutExpired:
            controller.kill()
            controller.wait()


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
            writer.writerow([os.stat(folder).st_ino, "" if folder == str(CGROUPS) else os.path.relpath(folder, CGROUPS)])


def oom_kills(cgroup):
    """memory.events oom_kill: processes of the cgroup killed by any OOM killer (the cgroup's or the whole VM's)."""
    with open(cgroup / "memory.events") as file:
        return int(dict(line.split() for line in file)["oom_kill"])


def memory_peak(cgroup):
    """memory.peak: the highest memory.current of the cgroup since it was created (bytes, zswap's pages included)."""
    return int((cgroup / "memory.peak").read_text())


def main():
    args, apps = parse_args()
    if os.geteuid() != 0:
        sys.exit("run it as root: sudo python3 run_apps.py ...")

    # 1. The run's results folder, emptied if it already exists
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
    bpftrace = controller = None
    try:
        # 3. The zswap pool limit, if given (used by the validation)
        if args.pool_percent is not None:
            POOL_PERCENT.write_text(str(args.pool_percent))

        # 4. Start the recording and wait for its first tick
        if not args.no_trace:
            bpftrace, recorder, first_tick = start_recording(out, apps)
            wait_first_tick(bpftrace, first_tick)

        if args.controller is not None:
            # On kill or a lost SSH session, leave through "finally", so that the controller does not stay behind
            for sig in (signal.SIGTERM, signal.SIGHUP):
                signal.signal(sig, lambda number, _: sys.exit(128 + number))
            controller = start_controller(out, apps, args.controller)

        # 5. Run the workloads; then, while the cgroups exist and bpftrace still runs, save what needs them
        times = run_workloads(apps, out, args.timeout)
        if controller is not None:
            # It must have lived as long as the applications. No run.csv otherwise: the run is not "done"
            if controller.poll() is not None:
                sys.exit(f"the controller stopped during the run, see {out / 'controller.log'}")
            stop_controller(controller)
        save_cgroup_names(out / "cgroups.csv")
        if bpftrace is not None:
            save_bpf_progs(out / "bpf_progs.json")

        # 6. One row per application in run.csv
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
        if controller is not None:
            stop_controller(controller)  # before the cgroups are removed
        # Stop the recording: bpftrace prints its maps one last time, and the recorder thread writes them
        if bpftrace is not None:
            stop_bpftrace(bpftrace)
            recorder.join()
        POOL_PERCENT.write_text(initial_zswap_pool_size)
        for app in apps:
            try:
                app["cgroup"].rmdir()
            except OSError as error:
                print(f"warning: cannot remove {app['cgroup']}: {error}", file=sys.stderr)

    if bpftrace is not None and bpftrace.returncode != 0:
        sys.exit(f"bpftrace exited with code {bpftrace.returncode}")
    print(f"results in {out}")


if __name__ == "__main__":
    main()
