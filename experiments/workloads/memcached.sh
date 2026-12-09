#!/usr/bin/env bash
# memcached under a memtier_benchmark load (see README.md in this folder for the installation).
# The server runs in the application's cgroup (run_apps.py starts this script there); the client moves itself to the
# root cgroup, so that its memory is not charged to memcached.
#   1. load: every key is written once, in key order, by a single connection, so that neighbouring keys share
#            pages: the hot keys end up on the same pages, and the pages of cold keys can go cold as a whole
#            (with several connections, their key ranges interleave and every page mixes hot and cold keys)
#   2. run:  MC_REQUESTS requests per client connection (8 connections), 1 set for 9 gets, keys drawn from a Gaussian
#            centred on the middle of the key range: the middle keys are hot, the keys at both ends go cold.
#            Each connection draws its own keys (--distinct-client-seed), instead of the same sequence 8 times
# Values are random bytes (--random-data); memtier's default value is one repeated character, which compresses
# far better than real data.
# The amount of work is fixed, so the duration (run.csv) measures the slowdown; memtier prints the throughput and
# latency percentiles of each phase in the log ("Totals" lines).
#
# Settings, through the environment (sudo resets it: sudo env MC_KEYS=4000000 python3 run_apps.py ...):
#   MC_THREADS   memcached worker threads (default 4)
#   MC_KEYS      number of keys (default 1000000, about 1.2 GB with 1 KB values)
#   MC_VALUE     value size in bytes (default 1024)
#   MC_REQUESTS  requests per client connection in the run phase (default 500000)
set -e
THREADS=${MC_THREADS:-4}
KEYS=${MC_KEYS:-1000000}
VALUE=${MC_VALUE:-1024}
REQUESTS=${MC_REQUESTS:-500000}
PORT=11211

# -m: memory for items in MB, a cap allocated only when used, high enough that no key is evicted
# -u: memcached refuses to run as root without a user to switch to
# -o no_lru_crawler: the LRU crawler, on by default, walks all items in the background, which would touch the pages
#    of cold keys and bring them back from zswap
memcached -u nobody -p "$PORT" -t "$THREADS" -m 32768 -o no_lru_crawler &
SERVER=$!
# At the end, stop the server and wait for it, so that the cgroup is empty when run_apps.py removes it
trap 'kill $SERVER; wait $SERVER' EXIT
# Wait until the server accepts connections
until (echo > /dev/tcp/127.0.0.1/"$PORT") 2>/dev/null; do sleep 0.1; done

# The client: a shell that moves itself to the root cgroup, then becomes memtier_benchmark
client() {
    sh -c 'echo 0 > /sys/fs/cgroup/cgroup.procs && exec "$@"' sh \
        memtier_benchmark -s 127.0.0.1 -p "$PORT" -P memcache_text \
        --key-maximum="$KEYS" --data-size="$VALUE" --random-data --distinct-client-seed --hide-histogram "$@"
}

# load: one thread, one connection; --pipeline keeps it fast without changing the order of the keys
client -t 1 -c 1 --pipeline=32 --ratio=1:0 --key-pattern=P:P --requests=allkeys
# run: 2 threads x 4 connections
client -t 2 -c 4 --ratio=1:9 --key-pattern=G:G --requests="$REQUESTS"
