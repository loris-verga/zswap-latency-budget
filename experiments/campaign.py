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
    python3 campaign.py controlled   no memory.max: controller.py sets memory.high. Each app alone at each of its thread
                                     counts, and the three together at 1 or 4 threads
A variant of the controller goes to its own folder, so that it is not skipped as already done:
    python3 campaign.py controlled --name backoff --controller-options="--backoff 0.25"
Limits are in % of the app's peak memory, the highest memory_peak of its reference runs. The zone of an app is 5
limits where it goes from about 1.2x to 5x slower than its references; its light, middle and strong limits are the
2nd, 3rd and 4th. Its curve adds the limits above its zone, where it runs at about full speed (99 %, then every 5 %), and limits below
it, where it collapses.
Its zswap budget is 30 % of its limit, except in sensitivity. Each configuration runs 3 times (rounds).
A run still going after 10x the duration of its reference is stopped (run.csv: timed_out).
Results in results/campaign/<phase>/<run>/ (controlled: results/campaign/controlled[-<name>]/<run>/); a run already
done (its run.csv exists) is skipped.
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
BUDGET = 30             # zswap budget, % of the memory limit
THREADS = 4             # thread count of the curve and the sensitivity
CUT = 10                # a run is stopped after CUT x the duration of its reference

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
    "gap": {"threads": [1, 4, 8], "env": "OMP_NUM_THREADS", "command": f"{HOME}/workloads/gapbs/pr -f {GRAPH} -n 5",
            "perf": ("trial_s", False), "above": [], "zone": [99.5, 99, 98, 96, 94], "below": [92, 90]},
    "duckdb": {"threads": [1, 4, 8], "env": "DUCK_THREADS",
               "command": f"{HOME}/workloads/duckdb-venv/bin/python workloads/duckdb_tpch.py",
               "perf": ("queries_s", False),
               "above": [99, 95, 90, 85, 80, 75], "zone": [70, 65, 60, 55, 50], "below": [45, 40]},
}


def row(folder, app):
    """The row of app in folder/run.csv, or None if the run was not done."""
    path = RESULTS / folder / "run.csv"
    if not path.exists():
        return None
    with open(path, newline="") as file:
        return next(r for r in csv.DictReader(file) if r["name"] == app)


def references(app, threads=None):
    """The reference runs of app (at threads, or at every thread count): [(folder, run.csv row)]."""
    pattern = f"ref/{app}-t{threads or '*'}-r*"
    runs = [(f, row(f, app)) for f in (Path(p).relative_to(RESULTS) for p in sorted(glob.glob(str(RESULTS / pattern))))]
    runs = [(f, r) for f, r in runs if r]
    if not runs:
        sys.exit(f"no reference run {pattern} in {RESULTS}: run the ref phase first")
    return runs


def peak_memory(app):
    """The highest memory_peak (bytes) among the reference runs of app."""
    return max(int(r["memory_peak"]) for _, r in references(app))


def reference_duration(app, threads):
    """The median duration (s) of the reference runs of app at threads."""
    return statistics.median(float(r["end"]) - float(r["start"]) for _, r in references(app, threads))


def performance(folder, app):
    """The performance of app in folder (APPS[app]["perf"]), or None if the run was stopped, OOM-killed or failed."""
    r = row(folder, app)
    if r is None or r["timed_out"] == "True" or int(r["oom_kills"]) or r["exit_code"] != "0":
        return None
    return workload_performance(RESULTS / folder / f"{app}.log").get(APPS[app]["perf"][0])


def slowdown(folder, app, threads):
    """How many times slower app is in folder than in its reference runs at threads (inf if it was stopped)."""
    p = performance(folder, app)
    if p is None:
        return float("inf")
    base = statistics.median(performance(f, app) for f, _ in references(app, threads))
    return base / p if APPS[app]["perf"][1] else p / base


def limits(app, limit, budget):
    """(memory.max, memory.zswap.max) of app as strings: limit % of its peak memory ("max" if limit is None), and a
    zswap budget of budget % of that limit (of the peak memory without a limit)."""
    peak = peak_memory(app)
    if limit is None:
        return "max", str(peak * budget // 100)
    memory_max = int(peak * limit / 100)  # limit can be a half percent
    return str(memory_max), str(memory_max * budget // 100)


def runs(phase, name=None):
    """The runs of a phase, in order: [(folder, [(app, threads, memory.max, memory.zswap.max)], timeout or None)].
    name: the controller variant (phase controlled only)."""
    zones = {app: APPS[app]["zone"] for app in APPS}
    plan = []
    for r in range(1, ROUNDS + 1):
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
        elif phase == "controlled":
            top = f"controlled-{name}" if name else "controlled"
            for app in APPS:
                for t in APPS[app]["threads"]:
                    plan.append((f"{top}/{app}-t{t}-b{BUDGET}-r{r}", [(app, t, *limits(app, None, BUDGET))],
                                 CUT * reference_duration(app, t)))
            for t in (1, 4):
                plan.append((f"{top}/t{t}-r{r}", [(app, t, *limits(app, None, BUDGET)) for app in APPS],
                             CUT * max(reference_duration(app, t) for app in APPS)))
    return plan


def run(folder, apps, timeout, controller=None):
    """One run of run_apps.py, as root, with all the given applications at once; each one's thread count is passed
    in its own environment variable.
    controller: options of controller.py to run it during the run, None to run without it."""
    if any(app == "gap" for app, *_ in apps):
        # Read the graph outside GAP's cgroup, so that its file cache is not charged to GAP
        subprocess.run(["cat", str(GRAPH)], stdout=subprocess.DEVNULL, check=True)
    command = ["sudo", "env", *[f"{APPS[app]['env']}={t}" for app, t, *_ in apps],
               sys.executable, "run_apps.py", f"{RESULTS.name}/{folder}"]
    if timeout:
        command += ["--timeout", f"{timeout:.0f}"]
    if controller is not None:
        # The applications of a run all have the same thread count, which the controller needs for its estimate
        command.append(f"--controller=--threads {apps[0][1]} {controller}")
    for app, t, memory_max, zswap_max in apps:
        command += ["--app", app, APPS[app]["command"], memory_max, zswap_max]
    subprocess.run(command, cwd=EXPERIMENTS, check=True)


def mb(value):
    return value if value == "max" else f"{int(value) // 2**20}M"


def main():
    parser = argparse.ArgumentParser(description="Run one phase of the campaign.")
    parser.add_argument("phase", choices=["ref", "curve", "threads", "sensitivity", "together", "controlled"])
    parser.add_argument("--controller-options", default="", help="options of controller.py (phase controlled)")
    parser.add_argument("--name", help="name of the controller variant, added to the results folder")
    parser.add_argument("--dry-run", action="store_true", help="print the runs without starting them")
    args = parser.parse_args()

    controlled = args.phase == "controlled"
    if (args.controller_options or args.name) and not controlled:
        parser.error("--controller-options and --name are for the controlled phase")
    if args.controller_options and not args.name:
        parser.error("give --name with --controller-options, to keep these results apart")
    plan = runs(args.phase, args.name)
    todo = [p for p in plan if not (RESULTS / p[0] / "run.csv").exists()]
    print(f"{args.phase}: {len(plan)} runs, {len(plan) - len(todo)} already done", flush=True)
    for i, (folder, apps, timeout) in enumerate(todo, 1):
        print(f"[{i}/{len(todo)}] {folder}: " + ", ".join(f"{app} {t} threads, memory.max {mb(m)}, zswap {mb(z)}"
                                                          for app, t, m, z in apps)
              + (f", stopped after {timeout:.0f} s" if timeout else ""), flush=True)
        if not args.dry_run:
            run(folder, apps, timeout, args.controller_options if controlled else None)


if __name__ == "__main__":
    main()
