Controller versions at target T = 10 % (medians; slowdown vs no limit, DRAM saved vs mean usage).

| version | change | memcached | DuckDB | GAP (own trials) | phased |
|---|---|---|---|---|---|
| v0 | fixed 3 % step, k = 1 | 1.05×, 43 % saved | 1.38×, 28 % saved | 1.59×, 1 % saved | — |
| v1 | proportional step, 60 s pause, k = 1 | — | 1.22×, 24 % saved | 1.23×, 0 % saved | — |
| k fitted | k = 2.2, step 3 % | 1.00×, 36 % saved | 1.07×, 22 % saved | 1.16×, 0 % saved | — |
| step 6 % | step 6 % | 1.01×, 46 % saved | 1.04×, 20 % saved | 1.12×, 1 % saved | 1.37×, 19 % saved |
| backoff | pause doubles after any x ≥ 2 | 1.01×, 45 % saved | 1.04×, 21 % saved | 1.15×, 0 % saved | 1.31×, 10 % saved |
| probe 6 % | pause doubles only after a failed probe | 1.03×, 46 % saved | 1.04×, 22 % saved | 1.18×, 0 % saved | 1.35×, 20 % saved |
| final | probe rule, step 12 % | 1.04×, 49 % saved | 1.04×, 21 % saved | 1.15×, 1 % saved | 1.18×, 25 % saved |
