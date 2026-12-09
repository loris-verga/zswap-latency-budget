# Workloads

Each workload runs in its own cgroup through `run_apps.py`, from `experiments/`:
`sudo python3 run_apps.py <folder> --app <name> "<command>" <memory.max> <memory.zswap.max>`.

| Workload | What it is | Command |
|---|---|---|
| `mock_application.py` | 1 GB, pages compress ~4:1, random writes | `workloads/mock_application.py` |
| `incompressible_application.py` | 1 GB of random bytes, random writes | `workloads/incompressible_application.py` |
| `streaming_application.py` | 1 GB, pages compress ~4:1, sequential sweeps | `workloads/streaming_application.py` |
| [GAP benchmark suite](https://github.com/sbeamer/gapbs) | graph kernels (PageRank, BC, BFS, ...), OpenMP | `"$HOME/workloads/gapbs/pr -f $HOME/workloads/kron23.sg -n 20"` (read `kron23.sg` once outside the cgroup first, e.g. `cat ~/workloads/kron23.sg > /dev/null`, so that its page cache is not charged to GAP) |
| [memcached](https://memcached.org) + [memtier_benchmark](https://github.com/RedisLabs/memtier_benchmark) | key-value cache under a client load | `workloads/memcached.sh` (settings at the top of the script) |
| [DuckDB](https://duckdb.org) TPC-H | in-memory analytical database: the 22 TPC-H queries | `"$HOME/workloads/duckdb-venv/bin/python workloads/duckdb_tpch.py"` (settings at the top of the script) |

Settings are environment variables (listed at the top of each script). sudo drops the variables of your shell, so
set them after sudo, with env: `sudo env OMP_NUM_THREADS=4 python3 run_apps.py ...` (GAP threads),
`sudo env MC_THREADS=4 ...` (memcached), `sudo env DUCK_THREADS=4 ...` (DuckDB).

## Installation (once, in `~/workloads`)

Following each project's documentation:

```bash
mkdir -p ~/workloads && cd ~/workloads

# memcached (https://github.com/memcached/memcached/wiki/Install); its system service is not used
sudo apt install memcached
sudo systemctl disable --now memcached

# memtier_benchmark (https://github.com/RedisLabs/memtier_benchmark#building-and-installing)
sudo apt install build-essential autoconf automake libpcre3-dev libevent-dev pkg-config zlib1g-dev libssl-dev
git clone https://github.com/RedisLabs/memtier_benchmark.git
cd memtier_benchmark && autoreconf -ivf && ./configure && make && sudo make install && cd ..

# GAP (https://github.com/sbeamer/gapbs#quick-start); the graph is generated once: Kronecker, 2^23 vertices
# (~1.1 GB once loaded, 1.1 GB file). 2^24 (~2.3 GB, 2.1 GB file) does not fit with its file cache in the
# 3.9 GB of zswap_s (mem=5G): even alone, it would put the whole machine under pressure
git clone https://github.com/sbeamer/gapbs.git
make -C gapbs
gapbs/converter -g 23 -b kron23.sg

# DuckDB (https://duckdb.org/docs/installation/?environment=python), in its own Python environment;
# run_apps.py runs the script with that environment's python (see the table above)
sudo apt install python3-venv
python3 -m venv duckdb-venv
duckdb-venv/bin/pip install duckdb
# the TPC-H extension, installed for root (run_apps.py runs the workloads as root), so that no run downloads it
sudo duckdb-venv/bin/python -c "import duckdb; duckdb.sql('INSTALL tpch')"
```
