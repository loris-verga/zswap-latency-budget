#!/usr/bin/env bash
# Installs the workloads in ~/workloads, once, on the machine that runs the experiments (Ubuntu 24.04):
#     bash experiments/workloads/install_workloads.sh
# Run it as the user who runs the experiments, not with sudo: it calls sudo where needed.
# A step already done is skipped, so the script can run again after a failure.
set -e
mkdir -p ~/workloads
cd ~/workloads

sudo apt-get update
sudo apt-get install -y git memcached build-essential autoconf automake libpcre3-dev libevent-dev pkg-config \
    zlib1g-dev libssl-dev python3-venv

# memcached (https://github.com/memcached/memcached/wiki/Install): memcached.sh starts its own server, so the
# system service is not used
sudo systemctl disable --now memcached

# memtier_benchmark (https://github.com/RedisLabs/memtier_benchmark#building-and-installing)
if ! command -v memtier_benchmark > /dev/null; then
    [ -d memtier_benchmark ] || git clone https://github.com/RedisLabs/memtier_benchmark.git
    (cd memtier_benchmark && autoreconf -ivf && ./configure && make -j"$(nproc)" && sudo make install)
fi

# GAP (https://github.com/sbeamer/gapbs#quick-start); the graph is generated once: Kronecker, 2^23 vertices
# (~1.1 GB once loaded, 1.1 GB file). 2^24 (~2.3 GB, 2.1 GB file) does not fit with its file cache in the
# 3.9 GB of the server (mem=5G): even alone, it would put the whole machine under pressure
[ -d gapbs ] || git clone https://github.com/sbeamer/gapbs.git
make -C gapbs -j"$(nproc)"
[ -f kron23.sg ] || gapbs/converter -g 23 -b kron23.sg

# DuckDB (https://duckdb.org/docs/installation/?environment=python), in its own Python environment, at the version
# of the campaign's runs; run_apps.py runs duckdb_tpch.py with that environment's python
[ -d duckdb-venv ] || python3 -m venv duckdb-venv
duckdb-venv/bin/pip install duckdb==2.0.1
# The TPC-H extension, installed for root (run_apps.py runs the workloads as root), so that no run downloads it
sudo duckdb-venv/bin/python -c "import duckdb; duckdb.sql('INSTALL tpch')"

echo "Workloads installed in ~/workloads"
