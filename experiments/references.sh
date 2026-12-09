#!/usr/bin/env bash
# Reference runs: each application alone, without a memory limit, at each of its thread counts, 3 times, traced.


set -e
cd "$(dirname "$0")"
GRAPH=$HOME/workloads/kron23.sg

for round in 1 2 3; do
    for t in 1 2 4; do
        sudo env MC_THREADS=$t python3 run_apps.py "ref/memcached-t$t-r$round" \
            --app memcached workloads/memcached.sh max max
    done
    for t in 1 4 8; do
        cat "$GRAPH" > /dev/null   # read the graph outside GAP's cgroup, so that its file cache is not charged to GAP
        sudo env OMP_NUM_THREADS=$t python3 run_apps.py "ref/gap-t$t-r$round" \
            --app gap "$HOME/workloads/gapbs/pr -f $GRAPH -n 20" max max
    done
    for t in 1 4 8; do
        sudo env DUCK_THREADS=$t python3 run_apps.py "ref/duckdb-t$t-r$round" \
            --app duckdb "$HOME/workloads/duckdb-venv/bin/python workloads/duckdb_tpch.py" max max
    done
done
