#!/usr/bin/env python3
"""Pressure-only memory controller: adjusts memory.high of each cgroup from its memory pressure (PSI).

Usage (as root):
    sudo python3 controller.py /sys/fs/cgroup/APP [more ...] [options] --log controller.csv

The slowdown target T is turned once into a PSI target, thr = T / (k + T). An application stalled a share p of
the time runs 1 / (1 - p) times slower, so "slowdown <= T" means "p <= T / (1 + T)"; k corrects for the stall time
that PSI does not see: slowdown - 1 = k x p / (1 - p). k = 1: no correction. k is measured offline (from runs whose
slowdown is known); it can be one value for all cgroups (--k 2.2) or one per cgroup name (--k memcached=1.7,gap=2.4).
Then, every period, for each cgroup:
  p = share of the last period during which its tasks were stalled on memory (memory.pressure, "some")
  x = p / thr                             (the pressure relative to the target of this cgroup; --signal psi)
  With --signal both, the pages brought back per second r (zswpin + pswpin) are a second estimate of the slowdown,
  slowdown - 1 = c x r, with c (--page-cost-us) fitted on the same runs as k. They reach the target at
  r* = T / c, and x = max(p / thr, r / r*): the controller reacts to whichever of the two says it is further over.
  - during the warm-up (the first seconds after the controller saw the cgroup): nothing
  - memory.high = memory.high x (1 - step) ^ (1 - x), with x kept between 0 and 2, never below 64 MB:
    x = 0 lowers it by one step, x = 1 keeps it, x = 2 undoes one lowering exactly. The move starts from the limit
    in force, not from the usage (while memory.high is "max": a lowering starts from memory.current, and there is
    nothing to raise)
  - after a decision at x >= 2, no lowering during the pause: the last lowering took too much, so the next waits.
    A failed probe is the first x >= 2 within the two decisions after a lowering (GAP: its x jumps over 2 at most two
    decisions after a lowering). Each failed probe doubles the pause (60, 120, 240 s), up to --max-pause; any other
    x >= 2 (e.g. an app that grows) gets the short pause and leaves the count alone; three lowerings in a row
    (18 s below the target) reset the count. An app with no cold memory then pays for fewer and fewer probes; one
    that has some (memcached, DuckDB) or that grows (phased) keeps the short pause
  - memory.zswap.max = zswap_ratio x memory.high
memory.max is never touched. memory.high and memory.zswap.max get their initial values back when the controller
stops (SIGINT, SIGTERM or SIGHUP; not after SIGKILL).
"""
import argparse
import csv
import errno
import json
import math
import signal
import sys
import time
from pathlib import Path

from zswap_metrics import read_cgroup

MB = 2**20
FLOOR = 64 * MB  # memory.high never goes below this (safety bound)
GONE = (errno.ENOENT, errno.ENODEV)  # the cgroup does not exist (yet, or any more)
FIELDS = ["t", "name", "action", "pause_s", "x", "psi_pct", "threshold_pct", "memory_current", "high", "zswap_max",
          "zswap", "zswapped", "zswpin_s", "pswpin_s", "io_pct"]


def parse_args():
    p = argparse.ArgumentParser(description="Adjust memory.high of each cgroup from its memory PSI.")
    p.add_argument("cgroups", nargs="+", type=Path)
    p.add_argument("--target", type=float, default=0.10, help="slowdown target, 0.10 = 10%% (default)")
    p.add_argument("--k", type=parse_k, default={None: 1.0},
                   help="PSI correction, thr = target / (k + target): one value (default 1) or NAME=VALUE,... with "
                        "NAME the cgroup's folder name")
    p.add_argument("--period", type=float, default=6.0, help="seconds between decisions (default 6, as TMO)")
    p.add_argument("--step", type=float, default=0.03, help="relative change of memory.high per decision (default 0.03)")
    p.add_argument("--signal", choices=["psi", "both"], default="psi",
                   help="psi: memory PSI alone (default); both: also the pages brought back (zswpin + pswpin)")
    p.add_argument("--page-cost-us", type=float, default=13.4,
                   help="--signal both: slowdown - 1 per page brought back per second, in microseconds (default 13.4, "
                        "fitted on the long runs)")
    p.add_argument("--pause", type=float, default=60.0,
                   help="seconds without lowering after a decision at twice the target or more (default 60)")
    p.add_argument("--max-pause", type=float, default=240.0,
                   help="the pause doubles at each failed probe in a row, up to this (default 240; "
                        "--max-pause 60 = no doubling, as the runs of 12 Dec)")
    p.add_argument("--zswap-ratio", type=float, default=0.10, help="memory.zswap.max / memory.high (default 0.10)")
    p.add_argument("--warmup", type=float, default=10.0, help="seconds without decision at the start (default 10)")
    p.add_argument("--log", type=Path, default=Path("controller.csv"))
    p.add_argument("--dry-run", action="store_true", help="log the decisions without applying them")
    args = p.parse_args()
    if not (args.target > 0 and all(k > 0 for k in args.k.values()) and args.period > 0 and 0 < args.step < 1
            and 0 <= args.zswap_ratio <= 1 and args.warmup >= 0 and 0 <= args.pause <= args.max_pause
            and args.page_cost_us > 0):
        p.error("need target, k, period, page-cost-us > 0; 0 < step < 1; 0 <= zswap-ratio <= 1; warmup >= 0; "
                "0 <= pause <= max-pause")
    args.pages_target = args.target / (args.page_cost_us * 1e-6)  # pages brought back per second at the target
    # The PSI target of each cgroup, by its folder name. Names in --k that are not watched are ignored, so the same
    # options serve every app of a campaign phase.
    args.threshold = {}
    for path in args.cgroups:
        k = args.k.get(path.name, args.k.get(None))
        if k is None:
            p.error(f"--k gives no value for {path.name}")
        args.threshold[path.name] = args.target / (k + args.target)
    return args


def parse_k(text):
    """--k: "2.2" (every cgroup) or "memcached=1.7,duckdb=2.7" (per cgroup name). Returns {name or None: k}."""
    if "=" not in text:
        return {None: float(text)}
    pairs = (item.split("=") for item in text.split(","))
    return {name.strip(): float(value) for name, value in pairs}


def read_limit(path, name):
    value = (path / name).read_text().strip()
    return None if value == "max" else int(value)


def write_limit(path, name, value):
    (path / name).write_text("max" if value is None else str(value))


def decide(x, current, high, step, paused):
    """Return (new memory.high in bytes or None for "max", action).
    x: the pressure divided by its target; high: None while memory.high is "max"; paused: no lowering now."""
    x = min(x, 2.0)
    if x == 1 or (x < 1 and paused) or (x > 1 and high is None):
        return high, "hold"  # on the target, in the pause, or no limit to raise
    factor = (1 - step) ** (1 - x)  # 1 - step at x = 0, 1 / (1 - step) at x = 2
    if x < 1:
        return max(int((current if high is None else high) * factor), FLOOR), "lower"
    # Rounded up to a whole MB: a raise at x = 2 must not land under the limit before the lowering, even by one page
    return math.ceil(high * factor / MB) * MB, "raise"


def tick(path, states, writer, args):
    """One reading and decision for one cgroup. states keeps the previous reading of each cgroup."""
    try:
        now, when = read_cgroup(path), time.monotonic()
        high = read_limit(path, "memory.high")
        state = states.get(path)
        if state is None:  # first reading: only a reference
            states[path] = {"now": now, "when": when, "start": when, "pause_until": 0.0,
                             "lowers": 0, "failed": 0, "since_lower": None,
                            "initial": (high, read_limit(path, "memory.zswap.max"))}
            return
        old, dt = state["now"], when - state["when"]
        state.update(now=now, when=when)
        p = (now["psi_some_us"] - old["psi_some_us"]) / (dt * 1e6)
        threshold = args.threshold[path.name]
        x = p / threshold
        pause = 0  # the pause started by this decision, for the log
        if args.signal == "both":
            pages = (now["zswpin"] - old["zswpin"] + now["pswpin"] - old["pswpin"]) / dt
            x = max(x, pages / args.pages_target)
        if when - state["start"] < args.warmup:
            action = "warmup"
        else:
            if state["since_lower"] is not None:
                state["since_lower"] += 1  # decisions since the last lowering, this one included
            high, action = decide(x, now["memory_current"], high, args.step, when < state["pause_until"])
            state["lowers"] = state["lowers"] + 1 if action == "lower" else 0  # lowerings in a row
            if state["lowers"] >= 3:
                state["failed"] = 0  # the lowerings hold: back to the short pause
            if x >= 2:
                if state["since_lower"] in (1, 2):  # a failed probe: the pause doubles
                    state["failed"] += 1
                    pause = min(args.pause * 2 ** (state["failed"] - 1), args.max_pause)
                    state["since_lower"] = None  # one lowering, one probe
                else:  # pressure that no lowering caused (growth): the short pause
                    pause = args.pause
                state["pause_until"] = max(state["pause_until"], when + pause)  # never shortens a pause
                pause = state["pause_until"] - when  # the pause in force, for the log
            if action == "lower":
                state["since_lower"] = 0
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
        "t": f"{when:.3f}", "name": path.name, "action": action, "pause_s": f"{pause:.0f}" if pause else "",
        "x": f"{x:.2f}", "psi_pct": f"{100 * p:.2f}",
        "threshold_pct": f"{100 * threshold:.2f}", "memory_current": now["memory_current"],
        "high": "max" if high is None else high, "zswap_max": "max" if zswap_max is None else zswap_max,
        "zswap": now["zswap"], "zswapped": now["zswapped"],
        "zswpin_s": f"{(now['zswpin'] - old['zswpin']) / dt:.0f}",
        "pswpin_s": f"{(now['pswpin'] - old['pswpin']) / dt:.0f}",
        "io_pct": f"{100 * (now['io_some_us'] - old['io_some_us']) / (dt * 1e6):.2f}"})
    print(f"{path.name:<10} used {now['memory_current'] / MB:6.0f} MB  high "
          f"{'max' if high is None else f'{high / MB:.0f} MB':>8}  psi {100 * p:5.1f}% "
          f"(thr {100 * threshold:.1f}%)  x {x:4.2f}  {action}{' (dry run)' if args.dry_run else ''}", flush=True)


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
    settings["k"] = {name or "*": k for name, k in args.k.items()}  # JSON keys must be strings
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
