#!/usr/bin/env python3
"""Adaptive DRAM controller: adjusts memory.high of each cgroup from its memory pressure (version 3).

Usage (in the VM, as root):
    sudo python3 controller.py /sys/fs/cgroup/APP [more ...] [--config controller.json] [options] --log log.csv

Each interval, for each cgroup:
  - the pressure is the larger of PSI "some" and the estimated fault time:
    (zswap loads x fault_cost_us + disk swap-ins x disk_cost_us) / threads
  - pressure over the target: raise memory.high, unless the application has not used the last raise yet
  - pressure well under the target: lower memory.high, more slowly the closer to the target
  - otherwise: keep it
  - optionally (--backoff below 1): lower more slowly near the usage where the pressure last rose, to
    oscillate less around the application's working set
The estimate is there because PSI alone read about half of the measured slowdown. fault_cost_us was
fitted on one synthetic application on one machine: it should be measured again for other machines.
Settings, from weakest to strongest: built-in defaults, "default" in the config file, command line,
"apps" -> <cgroup name> in the config file. The settings used are saved next to the log (<log>.json).

Safety: memory.max is never touched; memory.high gets its initial value back when the controller stops
(not after SIGKILL or a crash of the machine); the controller stops with an error if it cannot write.
"""
import argparse
import csv
import errno
import json
import signal
import sys
import time
from collections import deque
from pathlib import Path

from zswap_metrics import read_cgroup

MB = 2**20
GONE = (errno.ENOENT, errno.ENODEV)  # the cgroup does not exist (yet, or any more)
FIELDS = ["t", "name", "memory_current", "zswap", "zswapped", "swap_current", "psi_pct", "psi_smooth_pct",
          "psi_target_pct", "zswpin_s", "pswpin_s", "high", "action", "estimate_pct", "pressure_pct"]

# name: (type, default, help). Each one is a command line option (--step-up) and a config key (step_up).
SETTINGS = {
    "target_slowdown": (float, 0.05, "tolerated slowdown, 0.05 = 5%%"),
    "psi_scale": (float, 1.0, "calibration of the PSI target, lower = more cautious"),
    "step_down": (float, 0.02, "largest relative decrease per interval"),
    "step_up": (float, 0.05, "largest relative increase per interval"),
    "deadband": (float, 0.8, "lower only under this fraction of the target"),
    "smoothing": (float, 0.3, "weight of the new value in the PSI average"),
    "window": (int, 3, "raise on the pressure average of this many intervals (1 = latest value)"),
    "fault_cost_us": (float, 15.0, "time one zswap load costs the application (0 = use PSI only)"),
    "disk_cost_us": (float, 100.0, "time one disk swap-in costs; an assumption, not measured"),
    "threads": (int, 1, "busy threads of the application, which share the fault time"),
    "headroom": (float, 0.05, "do not raise while memory.high is this far above the usage"),
    "panic_psi": (float, 30.0, "pressure percent above which memory.high is raised twice as much as step_up"),
    "warmup": (float, 10.0, "seconds without action after the application starts"),
    "stable_for": (float, 0.0, "also wait until memory grew under 2%% over this many seconds (0 = off)"),
    "min_mb": (int, 64, "never set memory.high below this"),
    "min_fraction": (float, 0.0, "never set memory.high below this fraction of the peak usage"),
    "backoff": (float, 1.0, "step_down multiplier near the usage where pressure last rose (1 = off)"),
    "backoff_for": (float, 60.0, "seconds that usage is remembered"),
    "backoff_margin": (float, 0.05, "how far above that usage the slower steps start, 0.05 = 5%%"),
    "max_swapin": (float, None, "raise above this many disk swap-ins per second"),
    "max_zswpin": (float, None, "raise above this many zswap loads per second"),
}


def check(s):
    """Stop on settings that would make the controller misbehave."""
    for name, (kind, default, _) in SETTINGS.items():  # the config file's values are not converted by argparse
        value = getattr(s, name)
        if value is None and default is None:
            continue
        accepted = (int,) if kind is int else (int, float)
        if isinstance(value, bool) or not isinstance(value, accepted):
            sys.exit(f"controller: {name} must be {'an integer' if kind is int else 'a number'}, not {value!r}")
    rules = [
        (s.target_slowdown > 0 and s.psi_scale > 0, "target_slowdown and psi_scale must be positive"),
        (0 < s.step_down < 0.5, "step_down must be between 0 and 0.5"),
        (0 < s.step_up <= 1, "step_up must be between 0 and 1"),
        (0 < s.deadband <= 1 and 0 < s.smoothing <= 1, "deadband and smoothing must be in (0, 1]"),
        (s.window >= 1 and s.threads >= 1, "window and threads must be at least 1"),
        (s.fault_cost_us >= 0 and s.disk_cost_us >= 0 and s.headroom >= 0, "costs and headroom: not negative"),
        (s.min_mb > 0 and 0 <= s.min_fraction <= 1, "min_mb must be positive, min_fraction in [0, 1]"),
        (s.warmup >= 0 and s.stable_for >= 0 and s.panic_psi > 0, "warmup, stable_for, panic_psi: invalid"),
        (0 < s.backoff <= 1 and s.backoff_for >= 0 and s.backoff_margin >= 0, "backoff settings: invalid"),
        (all(v is None or v > 0 for v in (s.max_swapin, s.max_zswpin)), "max_swapin, max_zswpin: positive"),
    ]
    for ok, message in rules:
        if not ok:
            sys.exit(f"controller: {message}")


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Adjust memory.high from memory pressure.")
    p.add_argument("cgroups", nargs="+", type=Path)
    p.add_argument("--config", type=Path, help="JSON file with default and per-application settings")
    p.add_argument("--interval", type=float, default=1.0, help="seconds between decisions")
    p.add_argument("--dry-run", action="store_true", help="log the decisions without applying them")
    p.add_argument("--log", type=Path, default=Path("controller_log.csv"))
    for name, (kind, _, text) in SETTINGS.items():
        p.add_argument("--" + name.replace("_", "-"), type=kind, help=text)
    args = p.parse_args(argv)
    if args.interval <= 0:
        p.error("--interval must be positive")
    if len({c.name for c in args.cgroups}) != len(args.cgroups):
        p.error("cgroup names must be different")

    config = json.loads(args.config.read_text()) if args.config else {}
    if set(config) - {"default", "apps"}:
        p.error('the config file accepts only "default" and "apps"')
    for section in [config.get("default", {}), *config.get("apps", {}).values()]:
        if set(section) - set(SETTINGS):  # a typo must not be ignored silently
            p.error(f"unknown settings in the config file: {sorted(set(section) - set(SETTINGS))}")

    args.settings = {}
    for path in args.cgroups:
        values = {name: default for name, (_, default, _) in SETTINGS.items()}
        values.update(config.get("default", {}))
        values.update({n: getattr(args, n) for n in SETTINGS if getattr(args, n) is not None})
        values.update(config.get("apps", {}).get(path.name, {}))
        s = argparse.Namespace(**values)
        check(s)
        s.psi_target = 100 * s.psi_scale * s.target_slowdown / (1 + s.target_slowdown)
        args.settings[path] = s
    return args


def decide(current, high, peak, psi, smooth, recent, swapin, zswpin, s, pressured_at=None):
    """Return (new memory.high in bytes, or None to leave it; action name). pressure values are in percent.
    pressured_at: usage at which the pressure recently rose, if remembered (see backoff)."""
    target = s.psi_target
    # How far over its threshold the worst signal is (<= 0: none is over)
    over = recent / target - 1
    for rate, limit in ((swapin, s.max_swapin), (zswpin, s.max_zswpin)):
        if limit is not None and rate > limit:
            over = max(over, rate / limit - 1)
    panic = psi > s.panic_psi
    if over > 0 or panic:
        # No limit set, or the application has room it has not used yet: raising more would only overshoot
        if high is None or (not panic and high > current * (1 + s.headroom)):
            return None, "hold"
        step = 2 * s.step_up if panic else s.step_up * min(1.0, 0.25 + over)
        return int(max(high, current) * (1 + step)), "panic" if panic else "raise"
    # Lower only if both the latest and the smoothed pressure are well under the target
    worst = max(psi, smooth)
    if worst < s.deadband * target:
        base = current if high is None else min(high, current)
        floor = max(s.min_mb * MB, int(s.min_fraction * peak))
        step = s.step_down * (1 - worst / target)
        if pressured_at is not None and base * (1 - step) < pressured_at * (1 + s.backoff_margin):
            step *= s.backoff
        new = max(int(base * (1 - step)), floor)
        if high is not None and new >= high:  # at the floor, or usage far below the limit
            return None, "hold"
        return new, "lower"
    return None, "hold"


def read_high(path):
    value = (path / "memory.high").read_text().strip()
    return None if value == "max" else int(value)


def write_high(path, high):
    (path / "memory.high").write_text("max" if high is None else str(high))


def warmed_up(state, now, when, s):
    """Whether the application has started long enough ago, and (optionally) stopped growing."""
    if state["start"] is None:
        if now["memory_current"] <= s.min_mb * MB:
            return False
        state["start"] = when
    if state["ready"]:  # once warmed up, stays so
        return True
    history = state["history"]
    history.append((when, now["memory_current"]))
    while len(history) > 1 and history[1][0] <= when - s.stable_for:
        history.popleft()
    stable = s.stable_for == 0 or (when - history[0][0] >= s.stable_for
                                   and now["memory_current"] <= 1.02 * history[0][1])
    state["ready"] = when - state["start"] >= s.warmup and stable
    return state["ready"]


def tick(path, states, writer, args):
    """One measurement and decision for one cgroup. states keeps what is remembered about each cgroup."""
    s = args.settings[path]
    try:
        now, when = read_cgroup(path), time.monotonic()
        high = read_high(path)
        state = states.get(path)
        # First reading, or the cgroup was removed and created again: only a reference
        if state is None or state["now"]["cgroup_id"] != now["cgroup_id"]:
            states[path] = {"now": now, "when": when, "start": None, "ready": False, "smooth": 0.0, "peak": 0,
                            "history": deque(), "recent": deque(maxlen=s.window), "initial": high,
                            "pressured_at": None, "pressured_when": 0.0}
            return
        dt = when - state["when"]
        old = state["now"]
        psi = (now["psi_some_us"] - old["psi_some_us"]) / (dt * 1e4)  # µs stalled -> percent of the time
        pswpin = (now["pswpin"] - old["pswpin"]) / dt
        zswpin = (now["zswpin"] - old["zswpin"]) / dt
        # Share of the time lost to faults, in percent, from what the kernel counted
        estimate = (zswpin * s.fault_cost_us + pswpin * s.disk_cost_us) / s.threads / 1e4
        pressure = max(psi, estimate)
        state["smooth"] = s.smoothing * pressure + (1 - s.smoothing) * state["smooth"]
        state["recent"].append(pressure)
        state["peak"] = max(state["peak"], now["memory_current"])
        state.update(now=now, when=when)

        if not warmed_up(state, now, when, s):
            new, action = None, "warmup"
        else:
            recent = sum(state["recent"]) / len(state["recent"])
            if when - state["pressured_when"] > s.backoff_for:
                state["pressured_at"] = None
            new, action = decide(now["memory_current"], high, state["peak"], pressure, state["smooth"], recent,
                                 pswpin, zswpin, s, state["pressured_at"])
            if action in ("raise", "panic"):
                # Keep the highest usage of the episode: later raises happen at higher usages
                state["pressured_at"] = max(old["memory_current"], state["pressured_at"] or 0)
                state["pressured_when"] = when
        if new is not None and not args.dry_run:
            write_high(path, new)  # lowering it reclaims right away
            high = new
    except OSError as error:
        if error.errno not in GONE:
            raise  # e.g. not root: running on without control would give false results
        states.pop(path, None)
        return

    writer.writerow({
        "t": f"{when:.3f}", "name": path.name,
        **{k: now[k] for k in ("memory_current", "zswap", "zswapped", "swap_current")},
        "psi_pct": f"{psi:.3f}", "psi_smooth_pct": f"{state['smooth']:.3f}", "psi_target_pct": f"{s.psi_target:.3f}",
        "zswpin_s": f"{zswpin:.0f}", "pswpin_s": f"{pswpin:.0f}",
        "high": "max" if high is None else high, "action": action,
        "estimate_pct": f"{estimate:.3f}", "pressure_pct": f"{pressure:.3f}"})
    print(f"{path.name:<12} used {now['memory_current'] / MB:7.0f} MB  high "
          f"{'max' if high is None else f'{high / MB:.0f} MB':>8}  psi {psi:6.2f}%  est {estimate:6.2f}% "
          f"(target {s.psi_target:.2f}%)  {action}{' (dry run)' if args.dry_run else ''}", flush=True)


def restore(states, args):
    """Give each cgroup its initial memory.high back. One failure does not stop the others."""
    for path, state in states.items():
        try:
            if not args.dry_run:
                write_high(path, state["initial"])
        except OSError as error:
            if error.errno not in GONE:
                print(f"controller: cannot restore {path}: {error}", file=sys.stderr)


def main():
    args = parse_args()
    stop = []
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, lambda *_: stop.append(True))
    used = {"interval": args.interval, "dry_run": args.dry_run,
            "apps": {p.name: vars(s) for p, s in args.settings.items()}}
    Path(f"{args.log}.json").write_text(json.dumps(used, indent=2))
    states = {}
    with open(args.log, "w", newline="", buffering=1) as file:
        writer = csv.DictWriter(file, fieldnames=FIELDS)
        writer.writeheader()
        try:
            while not stop:
                for path in args.cgroups:
                    tick(path, states, writer, args)
                time.sleep(args.interval)
        finally:
            restore(states, args)


if __name__ == "__main__":
    main()