# Workloads

Each workload runs in its own cgroup through `run_apps.py`, from `experiments/`:
`sudo python3 run_apps.py <folder> --app <name> "<command>" <memory.max> <memory.zswap.max>`.

| Workload | What it is | Command |
|---|---|---|
| `mock_application.py` | 1 GB, pages compress ~4:1, random writes | `workloads/mock_application.py` |
| `incompressible_application.py` | 1 GB of random bytes, random writes | `workloads/incompressible_application.py` |
| `streaming_application.py` | 1 GB, pages compress ~4:1, sequential sweeps | `workloads/streaming_application.py` |
| `skewed_application.py` | 1 GB, pages compress ~4:1, almost all writes to a hot 20 % | `workloads/skewed_application.py` |
| `phased_application.py` | 1 GB in 16 chunks, pages compress ~4:1, four phases: growth, hot 20 %, full scans, another hot 20 % | `workloads/phased_application.py` |
| [GAP benchmark suite](https://github.com/sbeamer/gapbs) | graph kernels (PageRank, BC, BFS, ...), OpenMP | `"$HOME/workloads/gapbs/pr -f $HOME/workloads/kron23.sg -n 20"` (read `kron23.sg` once outside the cgroup first, e.g. `cat ~/workloads/kron23.sg > /dev/null`, so that its page cache is not charged to GAP) |
| [memcached](https://memcached.org) + [memtier_benchmark](https://github.com/RedisLabs/memtier_benchmark) | key-value cache under a client load | `workloads/memcached.sh` (settings at the top of the script) |
| [DuckDB](https://duckdb.org) TPC-H | in-memory analytical database: the 22 TPC-H queries | `"$HOME/workloads/duckdb-venv/bin/python workloads/duckdb_tpch.py"` (settings at the top of the script) |

Settings are environment variables (listed at the top of each script). sudo drops the variables of your shell, so
set them after sudo, with env: `sudo env OMP_NUM_THREADS=4 python3 run_apps.py ...` (GAP threads),
`sudo env MC_THREADS=4 ...` (memcached), `sudo env DUCK_THREADS=4 ...` (DuckDB).
