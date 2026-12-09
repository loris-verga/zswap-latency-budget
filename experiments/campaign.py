#!/usr/bin/env python3
"""Campaign: the applications at several memory limits, thread counts and rounds, traced, alone or together.
Run on zswap_s from experiments/, after references.sh; --dry-run prints the runs without starting them.
    python3 campaign.py solo          each app alone at 75, 50, 35 and 25 % of its peak memory, each of its thread
                                      counts (108 runs)
    python3 campaign.py sensitivity   memcached and GAP at 50 %, 4 threads, zswap budgets of 10, 30 and 60 % (18 runs)
    python3 campaign.py together      the three apps at once, each at 50 %, 35 % or without a limit, all at 1 thread or
                                      all at 4 (18 runs)
The peak memory of an app is the highest memory_peak of its reference runs, so that all its thread counts get the same
limits. The zswap budget is 30 % of the limit (of the peak without a limit), except in sensitivity.
Results in results/<phase>/<app>-t<threads>-l<limit %>-b<budget %>-r<round>/ (together: t<threads>-l<limit>-r<round>).
A run already done (its run.csv exists) is skipped, so the campaign can be started again after an interruption.
"""
import argparse
import csv
import glob
import os
import subprocess
import sys
from pathlib import Path

EXPERIMENTS = Path(__file__).resolve().parent
RESULTS = EXPERIMENTS.parent / "results"
HOME = Path(os.path.expanduser("~"))
GRAPH = HOME / "workloads/kron23.sg"
ROUNDS = 3
BUDGET = 30     # default zswap budget, % of the memory limit
TIMEOUT = 1200  # seconds: a run still going after 20 minutes is stopped (run.csv: timed_out), the campaign goes on

# For each application: its thread counts, the environment variable that sets them, and the command that runs it
APPS = {
    "memcached": {"threads": [1, 2, 4], "env": "MC_THREADS", "command": "workloads/memcached.sh"},
    "gap": {"threads": [1, 4, 8], "env": "OMP_NUM_THREADS",
            "command": f"{HOME}/workloads/gapbs/pr -f {GRAPH} -n 20"},
    "duckdb": {"threads": [1, 4, 8], "env": "DUCK_THREADS",
               "command": f"{HOME}/workloads/duckdb-venv/bin/python workloads/duckdb_tpch.py"},
}


def peak_memory(app):
    """The highest memory_peak (bytes) among the reference runs of app (results/ref/<app>-t*-r*/run.csv)."""
    peaks = []
    for path in glob.glob(str(RESULTS / f"ref/{app}-t*-r*/run.csv")):
        with open(path, newline="") as file:
            peaks += [int(row["memory_peak"]) for row in csv.DictReader(file)]
    if not peaks:
        sys.exit(f"no reference run for {app} in {RESULTS / 'ref'}: run references.sh first")
    return max(peaks)


def limits(app, limit, budget):
    """(memory.max, memory.zswap.max) of app as strings: limit % of its peak memory ("max" if limit is None), and a
    zswap budget of budget % of that limit (of the peak memory without a limit)."""
    peak = peak_memory(app)
    if limit is None:
        return "max", str(peak * budget // 100)
    memory_max = peak * limit // 100
    return str(memory_max), str(memory_max * budget // 100)


def runs(phase):
    """The runs of a phase, in order: [(folder, [(app, threads, memory.max, memory.zswap.max), ...])]."""
    plan = []
    for r in range(1, ROUNDS + 1):
        if phase == "solo":
            for limit in [75, 50, 35, 25]:
                for app in APPS:
                    for t in APPS[app]["threads"]:
                        plan.append((f"solo/{app}-t{t}-l{limit}-b{BUDGET}-r{r}", [(app, t, *limits(app, limit, BUDGET))]))
        elif phase == "sensitivity":
            for budget in [10, 30, 60]:
                for app in ["memcached", "gap"]:
                    plan.append((f"sensitivity/{app}-t4-l50-b{budget}-r{r}", [(app, 4, *limits(app, 50, budget))]))
        elif phase == "together":
            for limit in [50, 35, None]:
                for t in [1, 4]:
                    plan.append((f"together/t{t}-l{limit or 'none'}-r{r}",
                                 [(app, t, *limits(app, limit, BUDGET)) for app in APPS]))
    return plan


def run(folder, apps):
    """One run of run_apps.py, as root, with all the given applications at once; each one's thread count is passed
    in its own environment variable."""
    if any(app == "gap" for app, *_ in apps):
        # Read the graph outside GAP's cgroup, so that its file cache is not charged to GAP
        subprocess.run(["cat", str(GRAPH)], stdout=subprocess.DEVNULL, check=True)
    command = ["sudo", "env", *[f"{APPS[app]['env']}={t}" for app, t, *_ in apps],
               sys.executable, "run_apps.py", folder, "--timeout", str(TIMEOUT)]
    for app, t, memory_max, zswap_max in apps:
        command += ["--app", app, APPS[app]["command"], memory_max, zswap_max]
    subprocess.run(command, cwd=EXPERIMENTS, check=True)


def mb(value):
    return value if value == "max" else f"{int(value) // 2**20}M"


def main():
    parser = argparse.ArgumentParser(description="Run the solo campaign, the zswap budget sensitivity, or the runs "
                                                 "of the three applications together.")
    parser.add_argument("phase", choices=["solo", "sensitivity", "together"])
    parser.add_argument("--dry-run", action="store_true", help="print the runs without starting them")
    args = parser.parse_args()

    plan = runs(args.phase)
    todo = [(folder, apps) for folder, apps in plan if not (RESULTS / folder / "run.csv").exists()]
    print(f"{args.phase}: {len(plan)} runs, {len(plan) - len(todo)} already done", flush=True)
    for i, (folder, apps) in enumerate(todo, 1):
        print(f"[{i}/{len(todo)}] {folder}: " + ", ".join(f"{app} {t} threads, memory.max {mb(m)}, zswap {mb(z)}"
                                                          for app, t, m, z in apps), flush=True)
        if not args.dry_run:
            run(folder, apps)


if __name__ == "__main__":
    main()
