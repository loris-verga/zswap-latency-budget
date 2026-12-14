"""Load the long runs (results/campaign/long/): one row per app-run, with slowdown, DRAM saved and PSI.

Used by cost.py and figs.py. Definitions:
- perf: memcached 1e6/ops_per_s, GAP mean trial time, DuckDB query time, phased/skewed run duration (lower is better).
- measured window: memcached run phase, GAP trials, DuckDB queries, phased/skewed the whole run.
- slow = perf / median perf of the unlimited refs (long/ref/, same app and threads); together runs use long/together-none/.
- dram_saved = 1 - mean memory.current over the window / the same for the baseline (time average, not the peak).
- GAP's unlimited speed drifts from run to run (about +-13 %), so for its solo controlled runs `slow` is replaced by
  gap_self = mean trial time / median of its own trials that end before the controller's first decision.
- psi = mean memory PSI some over the window (fraction).
"""
import glob
import os
import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "experiments"))
from zswap_metrics import workload_performance  # noqa: E402

DEFAULT_DIR = ROOT / "imported-results/results-all/campaign/long"
FINAL = "probe12"  # the final controller: step 12 %, pause doubled after each failed probe (60/120/240 s)
TARGETS = (0.05, 0.10, 0.25)
APP_LABEL = {"memcached": "memcached", "duckdb": "DuckDB", "gap": "GAP PageRank", "phased": "phased", "skewed": "skewed"}


def _perf_and_window(d, app, run):
    start, end = float(run.start), float(run.end)
    p = workload_performance(f"{d}/{app}.log")
    if "ops_per_s" in p:
        return 1e6 / p["ops_per_s"], start + p["setup_s"], end - p["tail_s"]
    if "trial_s" in p:
        return p["trial_s"], end - p["useful_s"], end
    if "queries_s" in p:
        return p["queries_s"], end - p["useful_s"], end
    return end - start, start, end  # phased, skewed: fixed work, the duration is the performance


def _gap_self(d, run):
    """Mean trial time / median of the trials that end before the controller's first decision (same run)."""
    if not os.path.exists(f"{d}/controller.csv"):
        return float("nan")
    trials = pd.Series([float(t) for t in re.findall(r"^Trial Time:\s+([\d.]+)", open(f"{d}/gap.log").read(), re.M)])
    if trials.empty:
        return float("nan")
    ends = float(run.end) - (trials[::-1].cumsum()[::-1] - trials)  # the last trial ends with the run
    c = pd.read_csv(f"{d}/controller.csv")
    c = c[(c.name == "gap") & (c.action != "warmup")]
    before = trials[ends <= (c.t.min() if len(c) else float("inf"))]
    return trials.mean() / before.median() if len(before) else float("nan")


def phase_times(d, app="phased"):
    """Per-phase durations printed by phased_application.py: {"grow": s, ..., "total": s}."""
    text = open(f"{d}/{app}.log").read()
    out = {m[0]: float(m[1]) for m in re.findall(r"^phase (\w+): ([\d.]+) s", text, re.M)}
    total = re.search(r"^total: ([\d.]+) s", text, re.M)
    if total:
        out["total"] = float(total.group(1))
    return out


def load(long_dir=DEFAULT_DIR, phases=None, only_app=None):
    """All runs under long_dir/PHASE/RUN (only the given phases and app, if set)."""
    rows = []
    for d in sorted(glob.glob(f"{long_dir}/*/*")):
        if not os.path.exists(f"{d}/run.csv"):
            continue  # interrupted run
        phase, run_name = d.split("/")[-2], d.split("/")[-1]
        if (phases and phase not in phases) or (only_app and not run_name.startswith(f"{only_app}-")):
            continue
        runs = pd.read_csv(f"{d}/run.csv")
        cg = pd.read_csv(f"{d}/cgroups.csv")
        m = pd.read_csv(f"{d}/metrics.csv")
        threads = re.search(r"(?:^|-)t(\d+)-", run_name + "-")
        limit = re.search(r"-l([\d.]+)-r\d+$", run_name)
        for _, r in runs.iterrows():
            app = r["name"]
            mm = m[m.cgroup_id == cg[cg.name == app].cgroup_id.iloc[0]]
            perf, a, b = _perf_and_window(d, app, r)
            w = mm[(mm.t >= a) & (mm.t <= b)]
            dt = w.t.iloc[-1] - w.t.iloc[0]
            rows.append({"phase": phase, "run": run_name, "dir": d, "cfg": re.sub(r"-r\d+$", "", run_name),
                         "app": app, "threads": int(threads.group(1)) if threads else 4,
                         "limit_pct": float(limit.group(1)) if limit else None, "perf": perf,
                         "mem_mb": w.memory_current.mean() / 2**20,
                         "psi": (w.psi_some_us.iloc[-1] - w.psi_some_us.iloc[0]) / 1e6 / dt,
                         "oom": int(r.oom_kills), "timed_out": bool(r.timed_out),
                         "gap_self": _gap_self(d, r) if app == "gap" and len(runs) == 1 else float("nan")})
    df = pd.DataFrame(rows)
    ref = df[df.phase == "ref"].groupby(["app", "threads"])[["perf", "mem_mb"]].median()
    alone = df[df.phase == "together-none"].groupby("app")[["perf", "mem_mb"]].median()

    def baseline(r):
        if r.phase.startswith("together"):
            return alone.loc[r.app] if r.app in alone.index else None
        return ref.loc[(r.app, r.threads)] if (r.app, r.threads) in ref.index else None

    base = [baseline(r) for r in df.itertuples()]
    df["slow"] = [r.perf / b.perf if b is not None else float("nan") for r, b in zip(df.itertuples(), base)]
    df["dram_saved"] = [1 - r.mem_mb / b.mem_mb if b is not None else float("nan")
                        for r, b in zip(df.itertuples(), base)]
    df["slow_eval"] = df.gap_self.where(df.gap_self.notna(), df.slow)  # GAP solo controlled runs: gap_self
    return df


def short_gap_curve(campaign_dir):
    """GAP with fixed limits from the short campaign (campaign/curve, 5 trials, zswap budget 30 % of the limit):
    the only runs where a fixed limit binds GAP. In the long runs, % of peak never bound it (discarded)."""
    df = load(campaign_dir, phases=("ref", "curve"), only_app="gap")
    df = df[df.threads == 4]
    return df[df.phase == "curve"].groupby("limit_pct")[["slow", "dram_saved"]].median().sort_index(ascending=False)


def summary(df, phase, app, cfg=None):
    """Median, min and max of slow_eval, median dram_saved over the rounds of one configuration (None if absent)."""
    s = df[(df.phase == phase) & (df.app == app) & (df.threads == (1 if app in ("phased", "skewed") else 4))]
    if cfg is not None:
        s = s[s.cfg == cfg]
    if s.empty:
        return None
    return {"slow": s.slow_eval.median(), "slow_min": s.slow_eval.min(), "slow_max": s.slow_eval.max(),
            "saved": s.dram_saved.median(), "psi": s.psi.median(), "n": len(s)}


def controlled(name, target):
    return f"controlled-{name}-t{round(target * 100)}"
