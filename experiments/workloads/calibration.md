# Workloads on zswap_s: reference runs

Each application alone, without a memory limit, traced, 3 rounds (`experiments/references.sh`), with
`mem=5G` (3.9 GB of RAM). Median over the rounds. These are the baselines of the slowdowns, and the highest peak of
each application sets the limits of `campaign.py`.

| Application | Threads | Duration | Performance | Peak memory |
|---|---|---|---|---|
| memcached | 1 | 125 s | 168k req/s | 1,149 MB |
| memcached | 2 | 70 s | 330k req/s | 1,149 MB |
| memcached | 4 | 48 s | 482k req/s | 1,150 MB |
| GAP PageRank (kron23, 20 trials) | 1 | 255 s | 12.7 s per trial | 1,118 MB |
| GAP PageRank | 4 | 66 s | 3.25 s per trial | 1,118 MB |
| GAP PageRank | 8 | 33 s | 1.61 s per trial | 1,119 MB |
| DuckDB TPC-H (sf 1, 60 rounds) | 1 | 120 s | queries 114 s | 1,679 MB |
| DuckDB TPC-H | 4 | 45 s | queries 42.8 s | 1,562 MB |
| DuckDB TPC-H | 8 | 32 s | queries 31.1 s | 1,573 MB |

memcached stops at 4 threads: beyond, its client is the limit 
