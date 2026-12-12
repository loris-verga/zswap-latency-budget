#!/usr/bin/env python3
"""Pressure-only memory controller (v0): adjusts memory.high of each cgroup from its memory pressure (PSI).

Usage (as root):
    sudo python3 controller.py /sys/fs/cgroup/APP [more ...] [options] --log controller.csv

The slowdown target T is turned once into a PSI threshold, thr = T / (k + T). An application stalled a share p of
the time runs 1 / (1 - p) times slower, so "slowdown <= T" means "p <= T / (1 + T)"; k corrects for the stall time
that PSI does not see (k = 1: no correction).
Then, every period, for each cgroup:
  p = share of the last period during which its tasks were stalled on memory (memory.pressure, "some")
  - during the warm-up (the first seconds after the controller saw the cgroup): nothing
  - p <= thr: memory.high = min(memory.high, memory.current) x (1 - step), never below 64 MB
  - p >  thr: memory.high = max(memory.high, memory.current) x (1 + step)  (nothing while memory.high is "max")
  - memory.zswap.max = zswap_ratio x memory.high
memory.max is never touched. memory.high and memory.zswap.max get their initial values back when the controller
stops (SIGINT, SIGTERM or SIGHUP; not after SIGKILL).
"""
import argparse
import csv
import errno
import json
import signal
import sys
import time
from pathlib import Path

from zswap_metrics import read_cgroup

MB = 2**20
FLOOR = 64 * MB  # memory.high never goes below this (safety bound)
GONE = (errno.ENOENT, errno.ENODEV)  # the cgroup does not exist (yet, or any more)
FIELDS = ["t", "name", "action", "psi_pct", "threshold_pct", "memory_current", "high", "zswap_max",
          "zswap", "zswapped", "zswpin_s", "pswpin_s", "io_pct"]


def parse_args():
    p = argparse.ArgumentParser(description="Adjust memory.high of each cgroup from its memory PSI.")
    p.add_argument("cgroups", nargs="+", type=Path)
    p.add_argument("--target", type=float, default=0.10, help="slowdown target, 0.10 = 10%% (default)")
    p.add_argument("--k", type=float, default=1.0, help="PSI correction: thr = target / (k + target) (default 1)")
    p.add_argument("--period", type=float, default=6.0, help="seconds between decisions (default 6, as TMO)")
    p.add_argument("--step", type=float, default=0.03, help="relative change of memory.high per decision (default 0.03)")
    p.add_argument("--zswap-ratio", type=float, default=0.10, help="memory.zswap.max / memory.high (default 0.10)")
    p.add_argument("--warmup", type=float, default=10.0, help="seconds without decision at the start (default 10)")
    p.add_argument("--log", type=Path, default=Path("controller.csv"))
    p.add_argument("--dry-run", action="store_true", help="log the decisions without applying them")
    args = p.parse_args()
    if not (args.target > 0 and args.k > 0 and args.period > 0 and 0 < args.step < 1
            and 0 <= args.zswap_ratio <= 1 and args.warmup >= 0):
        p.error("need target, k, period > 0; 0 < step < 1; 0 <= zswap-ratio <= 1; warmup >= 0")
    args.threshold = args.target / (args.k + args.target)
    return args


def read_limit(path, name):
    value = (path / name).read_text().strip()
    return None if value == "max" else int(value)


def write_limit(path, name, value):
    (path / name).write_text("max" if value is None else str(value))


def decide(p, threshold, current, high, step):
    """Return (new memory.high in bytes or None for "max", action). high is None while memory.high is "max"."""
    if p <= threshold:
        base = current if high is None else min(high, current)
        return max(int(base * (1 - step)), FLOOR), "lower"
    if high is None:
        return None, "hold"  # no limit to raise
    return int(max(high, current) * (1 + step)), "raise"


def tick(path, states, writer, args):
    """One reading and decision for one cgroup. states keeps the previous reading of each cgroup."""
    try:
        now, when = read_cgroup(path), time.monotonic()
        high = read_limit(path, "memory.high")
        state = states.get(path)
        if state is None:  # first reading: only a reference
            states[path] = {"now": now, "when": when, "start": when,
                            "initial": (high, read_limit(path, "memory.zswap.max"))}
            return
        old, dt = state["now"], when - state["when"]
        state.update(now=now, when=when)
        p = (now["psi_some_us"] - old["psi_some_us"]) / (dt * 1e6)
        if when - state["start"] < args.warmup:
            action = "warmup"
        else:
            high, action = decide(p, args.threshold, now["memory_current"], high, args.step)
            if action != "hold" and not args.dry_run:
                write_limit(path, "memory.high", high)  # lowering it reclaims right away
                write_limit(path, "memory.zswap.max", int(args.zswap_ratio * high))
        zswap_max = read_limit(path, "memory.zswap.max")
    except OSError as error:
        if error.errno not in GONE:
            raise  # e.g. not root: running on without control would give false results
        states.pop(path, None)
        return

    writer.writerow({
        "t": f"{when:.3f}", "name": path.name, "action": action, "psi_pct": f"{100 * p:.2f}",
        "threshold_pct": f"{100 * args.threshold:.2f}", "memory_current": now["memory_current"],
        "high": "max" if high is None else high, "zswap_max": "max" if zswap_max is None else zswap_max,
        "zswap": now["zswap"], "zswapped": now["zswapped"],
        "zswpin_s": f"{(now['zswpin'] - old['zswpin']) / dt:.0f}",
        "pswpin_s": f"{(now['pswpin'] - old['pswpin']) / dt:.0f}",
        "io_pct": f"{100 * (now['io_some_us'] - old['io_some_us']) / (dt * 1e6):.2f}"})
    print(f"{path.name:<10} used {now['memory_current'] / MB:6.0f} MB  high "
          f"{'max' if high is None else f'{high / MB:.0f} MB':>8}  psi {100 * p:5.1f}% "
          f"(thr {100 * args.threshold:.1f}%)  {action}{' (dry run)' if args.dry_run else ''}", flush=True)


def restore(states, args):
    """Give each cgroup its initial memory.high and memory.zswap.max back. One failure does not stop the others."""
    if args.dry_run:
        return
    for path, state in states.items():
        high, zswap_max = state["initial"]
        try:
            write_limit(path, "memory.high", high)
            write_limit(path, "memory.zswap.max", zswap_max)
        except OSError as error:
            if error.errno not in GONE:
                print(f"controller: cannot restore {path}: {error}", file=sys.stderr)


def main():
    args = parse_args()
    stop = []
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, lambda *_: stop.append(True))
    settings = {k: v for k, v in vars(args).items() if k not in ("cgroups", "log")}
    Path(f"{args.log}.json").write_text(json.dumps(settings, indent=2))
    states = {}
    with open(args.log, "w", newline="", buffering=1) as file:  # run_apps.py waits for this file
        writer = csv.DictWriter(file, fieldnames=FIELDS)
        writer.writeheader()
        try:
            while not stop:
                for path in args.cgroups:
                    tick(path, states, writer, args)
                time.sleep(args.period)
        finally:
            restore(states, args)


if __name__ == "__main__":
    main()
