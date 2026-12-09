# Workloads

Each workload runs in its own cgroup through `run_apps.py`, from `experiments/`:
`sudo python3 run_apps.py <folder> --app <name> "<command>" <memory.max> <memory.zswap.max>`.

| Workload | What it is | Command |
|---|---|---|
| `mock_application.py` | 1 GB, pages compress ~4:1, random writes | `workloads/mock_application.py` |
| `incompressible_application.py` | 1 GB of random bytes, random writes | `workloads/incompressible_application.py` |
| `streaming_application.py` | 1 GB, pages compress ~4:1, sequential sweeps | `workloads/streaming_application.py` |
| [GAP benchmark suite](https://github.com/sbeamer/gapbs) | graph kernels (PageRank, BC, BFS, ...), OpenMP | `"$HOME/workloads/gapbs/pr -f $HOME/workloads/kron24.sg -n 10"` |
| [memcached](https://memcached.org) + [memtier_benchmark](https://github.com/RedisLabs/memtier_benchmark) | key-value cache under a client load | `workloads/memcached.sh` (settings at the top of the script) |

Threads: `sudo env OMP_NUM_THREADS=4 ...` (GAP), `sudo env MC_THREADS=4 ...` (memcached).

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

# GAP (https://github.com/sbeamer/gapbs#quick-start); the graph is generated once: Kronecker, 2^24 vertices
# (~2.3 GB once loaded; in a 4 GB VM use -g 22, ~0.6 GB)
git clone https://github.com/sbeamer/gapbs.git
make -C gapbs
gapbs/converter -g 24 -b kron24.sg
```
