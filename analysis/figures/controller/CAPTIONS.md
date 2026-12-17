# Figure captions: controller evaluation

All runs: long runs (~4 min at full speed), 4 threads (phased and skewed: 1 thread), 3 rounds unless stated,
Linux 7.1, zswap with lz4, zswap budget 10 % of the limit, `mem=5G`. Points are medians; whiskers span the
rounds (min to max). **Slowdown** is relative to the same app without a limit. **DRAM saved** is the drop in
*time-averaged* memory use against that run, not in peak memory. The controller is the final version: PSI
threshold `T / (k + T)` with k = 2.2, proportional step of up to 12 % every 6 s, and a pause after a failed
probe (60 s, doubling to 120 s and 240 s).

Regenerate: `python3 analysis/figs.py` and `python3 analysis/cost.py`.

## Figure 1: DRAM saved vs slowdown (`fig1_frontier`)

DRAM saved against slowdown for fixed memory limits (gray squares, labelled with the limit as a % of the
app's peak) and for the controller at three slowdown targets T (blue dots; whiskers span the 3 runs). The
three panels share both axes.

- **memcached and DuckDB.** The controller lands on or next to the frontier of the fixed limits without
  knowing it in advance. memcached saves 41–54 % at 1.01–1.05×. DuckDB saves 20–24 % at 1.05–1.10× and
  stays off its cliff: a fixed limit only 2.5 points below its best (67.5 % of peak) costs 1.34×.
- **GAP PageRank.** It has no cold memory: PageRank sweeps the whole graph at every iteration. In the short
  runs, every fixed limit from 99.5 % down to 90 % of the peak costs 3.1–5.7× while saving only 0.4–10 %.
  These points lie far off the shared scale, so arrows mark them at the edge. The short runs use a 30 %
  zswap budget and 5 trials; in the long runs a limit in % of peak never bound GAP. The controller detects
  this after a few failed probes and gives the memory back: about 1 % saved at 1.05–1.15×. GAP's speed
  without a limit drifts by about ±13 % between runs, so its controller points are measured against its own
  first trials, before the controller acts.

## Figure 2: Cost model (`fig3_cost`)

Cost = (a · DRAM + b · slowdown) / (a + b), where DRAM (mean usage) and slowdown are both relative to
running without a limit. No limit therefore costs 1, and lower is better. a and b express how much one
values memory against speed; each panel is one choice of (a, b). Only their ratio matters. Strategies:

- **Orange:** the same fixed limit for every app (70 % of its peak).
- **Gray:** the best fixed limit for that app and that (a, b), or no limit if that is cheaper. It is found
  by running every limit, which is an oracle a real system does not have.
- **Blue:** the controller with one target per preference, fixed in advance and the same for every app:
  T = 5 % when speed matters more, 10 % when balanced, 25 % when DRAM matters more. No tuning per app. The
  text in each bar is the limit or target used.

Results:

- **memcached:** the controller is within 0.04 of the oracle, and clearly better than the shared limit
  (0.78 vs 0.86 when balanced).
- **DuckDB:** all three strategies are within 0.04. 70 % of the peak happens to sit at DuckDB's best limit.
- **GAP:** the oracle chooses no limit (1.00). Any real fixed limit costs 1.53–2.60 (at 90 % of the
  peak, GAP is already 5.6× slower in the short runs, so the shared 70 % limit was not run). The
  controller costs 1.01–1.11: the price of its failed probes, highest at the strictest target.

phased and skewed have no sweep of fixed limits; their costs are in `cost_table.md`.

## Figure 3: Achieved vs target slowdown (`fig2_target`)

Achieved slowdown (extra run time against no limit) for each target. Dashed line: the target; shaded: over
target. Large markers are the median of 3 runs; small dots are the individual runs.

- **Alone:** memcached and DuckDB stay within every target. DuckDB at T = 5 % sits on the line (4.7 %).
  GAP exceeds 5 % and 10 % (median 15 %): each failed probe costs it time, so it can only meet targets
  above its probing cost (it meets 25 %).
- **Together (hollow, T = 10 %),** slowdown is against the three apps together without a limit:
  - memcached and DuckDB stay within target;
  - GAP reaches 16 %. Slowdown caused by co-location (CPU and cache sharing) does not show in memory PSI,
    so the controller cannot see it.
- **Held-out app phased (star, T = 10 %),** never used to fit k: 18 %, mostly from its growth phase, where
  a limit can only follow growth at one step per period (TMO §3.3).
- The second held-out app, skewed, is not plotted: 1.19× at T = 10 %, because PSI under-reads its lost
  time about twice as much as for the fitted apps (its own k ≈ 4.3 vs 2.2).

## Figure 4: The controller over time (`fig4_timeseries`)

Top: memory used (gray) and the limit set by the controller (`memory.high`, blue). Bottom: memory PSI
some per 6 s period, against the threshold for T = 10 % (4.35 %).

- **memcached** (left): the controller lowers the limit while PSI stays under the threshold, from 1.15 GB
  to about 520 MB in 80 s. Each probe that overshoots (PSI 11–12 %) is undone within one period, then the
  pause stops further lowering.
- **phased** (right; shaded areas show its phases):
  - grow: the limit rises one step per period behind the growing working set;
  - hot: it stays put;
  - scan: a failed probe is undone at once;
  - hot2: it descends to the 20 % of the data still in use (about 270 MB).

## Figure 5: Step size (`fig5_step`)

- **Left, at T = 10 %:** the maximum step per period. memcached saves 36 % → 46 % → 49 % with steps
  3 → 6 → 12 %, at 1.00–1.04×; DuckDB stays at 21–22 % saved and 1.04–1.07×. The 3 % point comes from an
  earlier version (60 s pause, no doubling); 6 % and 12 % differ only in the step.
- **Right, phased:** time of each phase against its run without a limit. The 12 % step lets the limit follow
  growth (2.81× → 1.75×) at a small cost in the scan and hot2 phases. Total: 1.35× → 1.18×.

## Table: controller versions at T = 10 % (`versions.md`)

Each version keeps the previous one and changes one thing, motivated by a problem seen in the previous
version's runs:

- **v0** (fixed step, k = 1): DuckDB 1.38×.
- **v1** (proportional step and a pause): DuckDB 1.22×.
- **k = 2.2** (fitted on the fixed-limit runs): DuckDB within target.
- **Step 6 %**: more savings, but phased's growth is 2.8×.
- **Backoff:** the doubling pause also caught phased's growth, so it saved only 10 %.
- **Doubling only after a failed probe:** phased saves 20 % again.
- **Step 12 %** (final): phased 1.18×, memcached saves 49 %.

The v1 runs did not include memcached.
