#!/usr/bin/env python3
"""Campaign: the three applications at several memory limits and thread counts, traced, alone or together.
Run on zswap_s (mem=5G, swap readahead by address: experiments/swap-readahead.md) from experiments/, one phase after
the other; --dry-run prints the runs.
    python3 campaign.py ref          each app alone without a limit, at each of its thread counts
    python3 campaign.py curve        each app alone at 4 threads, at each limit of its curve
    python3 campaign.py threads      each app alone at its other thread counts, at its light and strong limits
    python3 campaign.py sensitivity  each app alone at 4 threads and its middle limit, with zswap budgets of 10 and 60 %
    python3 campaign.py together     the three apps at once, each at its light limit, at its strong limit, or without a
                                     limit, all at 1 thread or all at 4
    python3 campaign.py overhead     each app alone at 4 threads and its middle limit, with and without the trace,
                                     5 rounds (the cost of the trace on the real apps)
Long runs (about 4 min each at full speed, so that controller.py has time to act), 4 threads, zswap budget 10 % of
the limit, results in results/campaign/long/; the limits are in % of the peak of the long reference runs:
    python3 campaign.py long-ref         each app alone without a limit
    python3 campaign.py long-fixed       each app alone at each of its fixed limits (LONG_LIMITS)
    python3 campaign.py long-controlled --name NAME [--controller-options="--target 0.25"]
                                         each app alone, no memory.max: controller.py sets memory.high and
                                         memory.zswap.max; results in long/controlled-NAME/
    python3 campaign.py long-together [--name NAME --controller-options=...]
                                         the three apps at once: without a limit (long/together-none/), or with the
                                         controller if --name is given (long/together-NAME/)
--rounds N runs only the first N rounds of a phase (default 3). --apps gap,duckdb gives the apps of long-ref and
long-controlled and their order (default: all three; "skewed" is the held-out synthetic app, see HELDOUT); --threads
2 runs them at another thread count than the 4 of the long phases (folders -t2-, own refs). A file
named STOP in this folder stops the phase before its next run: stopping a run by a signal would leave its workload
running.
Limits are in % of the app's peak memory, the highest memory_peak of its reference runs. The zone of an app is 5
limits where it goes from about 1.2x to 5x slower than its references; its light, middle and strong limits are the
2nd, 3rd and 4th. Its curve adds the limits above its zone, where it runs at about full speed (99 %, then every 5 %), and limits below
it, where it collapses.
Its zswap budget is 30 % of its limit, except in sensitivity. Each configuration runs 3 times (rounds).
A run still going after 10x the duration of its reference is stopped (run.csv: timed_out).
Results in results/campaign/<phase>/<run>/ (long phases: see above); a run already done (its run.csv exists) is
skipped.
"""
import argparse
import csv
import glob
import os
import statistics
import subprocess
import sys
from pathlib import Path

from zswap_metrics import workload_performance

EXPERIMENTS = Path(__file__).resolve().parent
RESULTS = EXPERIMENTS.parent / "results" / "campaign"
HOME = Path(os.path.expanduser("~"))
GRAPH = HOME / "workloads/kron23.sg"
ROUNDS = 3
STOP = EXPERIMENTS / "STOP"    # if this file exists, a phase stops before its next run
BUDGET = 30             # zswap budget, % of the memory limit
THREADS = 4             # thread count of the curve and the sensitivity
OVERHEAD_ROUNDS = 5     # rounds of the overhead phase: the trace's cost is a few %, close to memcached's noise
CUT = 10                # a run is stopped after CUT x the duration of its reference
LONG = "long/"          # results subfolder of the long phases
LONG_BUDGET = 10        # zswap budget of the long phases, % of the memory limit (sensitivity: 10 % beat 30 and 60 %)
# Length of the long runs, about 4 min each at full speed (5M requests, 15 rounds and 5 trials took 11 to 16 s)
LONG_ENV = {"memcached": ["MC_REQUESTS=100000000"], "duckdb": ["DUCK_ROUNDS=300"], "gap": [],
            "skewed": ["SKEW_TOUCHES=1200000000"], "phased": []}  # skewed: 8 min 38 s on the server
LONG_GAP_TRIALS = 60
# Fixed limits of the long-fixed phase (% of peak): around each app's knee in the curve phase; memcached 45-35 and
# DuckDB 67.5 added after the first night (memcached was still at 1.0-1.1x at 50 %, DuckDB went from 1.04x to 1.53x
# between 70 and 65 %). No GAP: its first ref run of a series holds 200-300 MB more for the whole run (1335 and 1546
# MiB against 1118), so % of the peak does not give limits that bind GAP; its fixed runs of the first night are in
# results/campaign/long-discarded/ (the short campaign has GAP at fixed limits)
LONG_LIMITS = {"memcached": [70, 60, 55, 50, 45, 40, 35], "duckdb": [85, 75, 70, 67.5, 65], "gap": []}
GAP = f"{HOME}/workloads/gapbs/pr -f {GRAPH} -n "  # + number of trials

# For each application: its thread counts, the environment variable that sets them, the command that runs it, its
# performance in its log (workload_performance) with whether higher is better, and the memory limits (% of its peak
# memory) above its zone, in it and below it, from the runs of 10 Dec at 4 threads (experiments/swap-readahead.md).
# The zone goes from about 1.2x slower to the last limit before the app collapses: 5x slower, or OOM-killed for
# memcached (1.18x at 55 %, 2.4x at 45 %, killed at 40 %). GAP has no gradual zone: 3.5x at 99 %, then about 5.5x
# from 96 % down; its zone spans that step
APPS = {
    "memcached": {"threads": [1, 2, 4], "env": "MC_THREADS", "command": "workloads/memcached.sh",
                  "perf": ("ops_per_s", True),
                  "above": [99, 95, 90, 85, 80, 75, 70, 65, 60], "zone": [55, 52.5, 50, 47.5, 45], "below": [40, 35]},
    "gap": {"threads": [1, 4, 8], "env": "OMP_NUM_THREADS", "command": GAP + "5",
            "perf": ("trial_s", False), "above": [], "zone": [99.5, 99, 98, 96, 94], "below": [92, 90]},
    "duckdb": {"threads": [1, 4, 8], "env": "DUCK_THREADS",
               "command": f"{HOME}/workloads/duckdb-venv/bin/python workloads/duckdb_tpch.py",
               "perf": ("queries_s", False),
               "above": [99, 95, 90, 85, 80, 75], "zone": [70, 65, 60, 55, 50], "below": [45, 40]},
}


# Held-out apps of the long phases (--apps skewed or phased in long-ref and long-controlled): never used to fit the
# controller's k, so their controlled runs test k on apps the fit has not seen. Synthetic, single-threaded, fixed work
# (the duration in run.csv is the performance), 1 GB of 4:1 compressible pages. skewed: a hot 20 % for the whole run;
# phased: four phases (growth, hot 20 %, full scans, another hot 20 %), the only app whose memory use changes.
HELDOUT = {"skewed": {"threads": 1, "env": None, "command": "workloads/skewed_application.py"},
           "phased": {"threads": 1, "env": None, "command": "workloads/phased_application.py"}}


def threads_of(app, threads=THREADS):
    """The thread count of app in the long phases (threads: --threads, for the three apps)."""
    return HELDOUT[app]["threads"] if app in HELDOUT else threads


def row(folder, app):
    """The row of app in folder/run.csv, or None if the run was not done."""
    path = RESULTS / folder / "run.csv"
    if not path.exists():
        return None
    with open(path, newline="") as file:
        return next(r for r in csv.DictReader(file) if r["name"] == app)


def command_of(app, long):
    """The command of app; the long phases run GAP for LONG_GAP_TRIALS trials."""
    return GAP + str(LONG_GAP_TRIALS) if long and app == "gap" else {**APPS, **HELDOUT}[app]["command"]


def references(app, threads=None, base=""):
    """The reference runs of app (at threads, or at every thread count) under base (LONG for the long phases):
    [(folder, run.csv row)]."""
    pattern = f"{base}ref/{app}-t{threads or '*'}-r*"
    runs = [(f, row(f, app)) for f in (Path(p).relative_to(RESULTS) for p in sorted(glob.glob(str(RESULTS / pattern))))]
    runs = [(f, r) for f, r in runs if r]
    if not runs:
        sys.exit(f"no reference run {pattern} in {RESULTS}: run the ref phase first")
    return runs


def peak_memory(app, base=""):
    """The highest memory_peak (bytes) among the reference runs of app; for the long phases, only those at the thread
    count of the long phases (the --threads refs must not move the limits of the 4-thread runs)."""
    threads = threads_of(app) if base == LONG else None
    return max(int(r["memory_peak"]) for _, r in references(app, threads, base))


def reference_duration(app, threads, base=""):
    """The median duration (s) of the reference runs of app at threads."""
    return statistics.median(float(r["end"]) - float(r["start"]) for _, r in references(app, threads, base))


def performance(folder, app):
    """The performance of app in folder (APPS[app]["perf"]), or None if the run was stopped, OOM-killed or failed."""
    r = row(folder, app)
    if r is None or r["timed_out"] == "True" or int(r["oom_kills"]) or r["exit_code"] != "0":
        return None
    return workload_performance(RESULTS / folder / f"{app}.log").get(APPS[app]["perf"][0])


def slowdown(folder, app, threads, base=""):
    """How many times slower app is in folder than in its reference runs at threads (inf if it was stopped)."""
    p = performance(folder, app)
    if p is None:
        return float("inf")
    ref = statistics.median(performance(f, app) for f, _ in references(app, threads, base))
    return ref / p if APPS[app]["perf"][1] else p / ref


def limits(app, limit, budget, base=""):
    """(memory.max, memory.zswap.max) of app as strings: limit % of its peak memory ("max" if limit is None), and a
    zswap budget of budget % of that limit (of the peak memory without a limit)."""
    peak = peak_memory(app, base)
    if limit is None:
        return "max", str(peak * budget // 100)
    memory_max = int(peak * limit / 100)  # limit can be a half percent
    return str(memory_max), str(memory_max * budget // 100)


def runs(phase, name=None, rounds=ROUNDS, apps=None, threads=THREADS):
    """The runs of a phase, in order: [(folder, [(app, threads, memory.max, memory.zswap.max)], timeout or None)],
    with a 4th item False for a run without the trace (overhead phase).
    name: the controller variant (long-controlled, long-together). rounds: how many rounds. apps: the apps of
    long-controlled, in order (default: all)."""
    zones = {app: APPS[app]["zone"] for app in APPS}
    plan = []
    for r in range(1, rounds + 1):
        if phase == "ref":
            for app in APPS:
                for t in APPS[app]["threads"]:
                    plan.append((f"ref/{app}-t{t}-r{r}", [(app, t, "max", "max")], None))
        elif phase == "curve":
            for app in APPS:
                for limit in APPS[app]["above"] + APPS[app]["zone"] + APPS[app]["below"]:
                    plan.append((f"curve/{app}-t{THREADS}-l{limit}-r{r}",
                                 [(app, THREADS, *limits(app, limit, BUDGET))],
                                 CUT * reference_duration(app, THREADS)))
        elif phase == "threads":
            for name, k in (("light", 1), ("strong", 3)):
                for app in APPS:
                    for t in APPS[app]["threads"]:
                        if t != THREADS:
                            plan.append((f"threads/{app}-t{t}-{name}-l{zones[app][k]}-r{r}",
                                         [(app, t, *limits(app, zones[app][k], BUDGET))],
                                         CUT * reference_duration(app, t)))
        elif phase == "sensitivity":
            for budget in (10, 60):
                for app in APPS:
                    limit = zones[app][2]
                    plan.append((f"sensitivity/{app}-t{THREADS}-l{limit}-b{budget}-r{r}",
                                 [(app, THREADS, *limits(app, limit, budget))],
                                 CUT * reference_duration(app, THREADS)))
        elif phase == "together":
            for name, k in (("light", 1), ("strong", 3), ("none", None)):
                for t in (1, 4):
                    plan.append((f"together/t{t}-{name}-r{r}",
                                 [(app, t, *limits(app, None if k is None else zones[app][k], BUDGET)) for app in APPS],
                                 CUT * max(reference_duration(app, t) for app in APPS)))
        elif phase == "overhead":
            # Trace overhead on the real apps: each app at its middle level, traced and untraced runs one after the
            # other, the order swapped every round so that a drift of the server does not favour one of them
            for app in APPS:
                limit = zones[app][2]
                pair = [True, False] if r % 2 else [False, True]
                for traced in pair:
                    plan.append((f"overhead/{app}-t{THREADS}-l{limit}-{'trace' if traced else 'notrace'}-r{r}",
                                 [(app, THREADS, *limits(app, limit, BUDGET))],
                                 CUT * reference_duration(app, THREADS), traced))
        elif phase == "long-ref":
            for app in apps or APPS:
                t = threads_of(app, threads)
                plan.append((f"{LONG}ref/{app}-t{t}-r{r}", [(app, t, "max", "max")], None))
        elif phase == "long-fixed":
            for app in APPS:
                for limit in LONG_LIMITS[app]:
                    plan.append((f"{LONG}fixed/{app}-t{THREADS}-l{limit}-r{r}",
                                 [(app, THREADS, *limits(app, limit, LONG_BUDGET, LONG))],
                                 CUT * reference_duration(app, THREADS, LONG)))
        elif phase == "long-controlled":
            # No memory.max; the zswap budget is 10 % of the peak until the controller sets it
            for app in apps or APPS:
                plan.append((f"{LONG}controlled-{name}/{app}-t{threads_of(app, threads)}-r{r}",
                             [(app, threads_of(app, threads), *limits(app, None, LONG_BUDGET, LONG))],
                             CUT * reference_duration(app, threads_of(app, threads), LONG)))
        elif phase == "long-together":
            plan.append((f"{LONG}together-{name or 'none'}/t{THREADS}-r{r}",
                         [(app, THREADS, *limits(app, None, LONG_BUDGET, LONG)) for app in APPS],
                         CUT * max(reference_duration(app, THREADS, LONG) for app in APPS)))
    return plan


def run(folder, apps, timeout, controller=None, long=False, traced=True):
    """One run of run_apps.py, as root, with all the given applications at once; each one's thread count is passed
    in its own environment variable.
    controller: options of controller.py to run it during the run, None to run without it.
    long: the run length of the long phases (LONG_ENV, LONG_GAP_TRIALS).
    traced: False to run without the eBPF trace (and without metrics.csv: run_apps.py --no-trace)."""
    if any(app == "gap" for app, *_ in apps):
        # Read the graph outside GAP's cgroup, so that its file cache is not charged to GAP
        subprocess.run(["cat", str(GRAPH)], stdout=subprocess.DEVNULL, check=True)
    lengths = [v for app, *_ in apps for v in LONG_ENV[app]] if long else []
    spec = {**APPS, **HELDOUT}
    command = ["sudo", "env", *[f"{spec[app]['env']}={t}" for app, t, *_ in apps if spec[app]["env"]], *lengths,
               sys.executable, "run_apps.py", f"{RESULTS.name}/{folder}"]
    if timeout:
        command += ["--timeout", f"{timeout:.0f}"]
    if not traced:
        command.append("--no-trace")
    if controller is not None:
        # The controller's zswap budget is the one of the long phases (the options given can still change it)
        command.append(f"--controller=--zswap-ratio {LONG_BUDGET / 100:g} {controller}")
    for app, t, memory_max, zswap_max in apps:
        command += ["--app", app, command_of(app, long), memory_max, zswap_max]
    subprocess.run(command, cwd=EXPERIMENTS, check=True)


def mb(value):
    return value if value == "max" else f"{int(value) // 2**20}M"


def main():
    parser = argparse.ArgumentParser(description="Run one phase of the campaign.")
    parser.add_argument("phase", choices=["ref", "curve", "threads", "sensitivity", "together", "overhead",
                                          "long-ref", "long-fixed", "long-controlled", "long-together"])
    parser.add_argument("--controller-options", default="", help="options of controller.py (long-controlled, long-together)")
    parser.add_argument("--name", help="name of the controller variant, added to the results folder")
    parser.add_argument("--rounds", type=int, help=f"run only the first rounds (default {ROUNDS}, overhead {OVERHEAD_ROUNDS})")
    parser.add_argument("--threads", type=int, default=THREADS,
                        help=f"thread count of the three apps in long-ref and long-controlled (default {THREADS}); "
                             "another count tests the controller's k outside the conditions it was fitted on")
    parser.add_argument("--apps", help="apps of long-ref and long-controlled, in order, separated by commas "
                                       "(default: the three apps; also: skewed, phased, the held-out apps)")
    parser.add_argument("--dry-run", action="store_true", help="print the runs without starting them")
    args = parser.parse_args()
    only = args.apps.split(",") if args.apps else None
    names = [*APPS, *HELDOUT]
    if only and (args.phase not in ("long-ref", "long-controlled") or any(app not in names for app in only)):
        parser.error(f"--apps is for long-ref and long-controlled, with names among {', '.join(names)}")
    if args.threads != THREADS and args.phase not in ("long-ref", "long-controlled"):
        parser.error("--threads is for long-ref and long-controlled")
    most = OVERHEAD_ROUNDS if args.phase == "overhead" else ROUNDS
    rounds = args.rounds if args.rounds is not None else most
    if not 1 <= rounds <= most:
        parser.error(f"--rounds must be between 1 and {most}")

    if (args.controller_options or args.name) and args.phase not in ("long-controlled", "long-together"):
        parser.error("--controller-options and --name are for the long-controlled and long-together phases")
    if (args.controller_options or args.phase == "long-controlled") and not args.name:
        parser.error("give --name for a controller run, to keep its results apart")
    controlled = args.name is not None  # long-together without --name: no controller
    plan = runs(args.phase, args.name, rounds, only, args.threads)
    todo = [p for p in plan if not (RESULTS / p[0] / "run.csv").exists()]
    print(f"{args.phase}: {len(plan)} runs, {len(plan) - len(todo)} already done", flush=True)
    for i, (folder, apps, timeout, *untraced) in enumerate(todo, 1):
        traced = untraced[0] if untraced else True
        print(f"[{i}/{len(todo)}] {folder}: " + ", ".join(f"{app} {t} threads, memory.max {mb(m)}, zswap {mb(z)}"
                                                          for app, t, m, z in apps)
              + (f", stopped after {timeout:.0f} s" if timeout else "") + ("" if traced else ", no trace"), flush=True)
        if not args.dry_run:
            if STOP.exists():
                sys.exit(f"{STOP} exists: stopped before {folder}")
            run(folder, apps, timeout, args.controller_options if controlled else None, args.phase.startswith("long-"),
                traced)


if __name__ == "__main__":
    main()
