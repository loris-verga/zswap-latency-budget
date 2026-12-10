#!/usr/bin/env bash
# memcached under a memtier_benchmark load. The server runs in the application's cgroup
#   1. load: every key is written once
#   2. run:  1 set for 9 gets, keys drawn from a Gaussian centred on the middle of the key range: the middle keys are
#            hot, the keys at both ends go cold
set -e
THREADS=${MC_THREADS:-4}            # memcached worker threads
REQUESTS=${MC_REQUESTS:-5000000}    # requests of the run phase, in total
KEYS=1000000                        # 1 KB values: about 1.2 GB
PORT=11211

# -m: memory for items in MB, allocated only when used, high enough that no key is evicted
# -u: memcached refuses to run as root without a user to switch to
# no_lru_crawler, no_lru_maintainer: no background thread walking the items, which would bring cold pages back
# hashpower=20: a hash table sized for the keys from the start (2^20 buckets hold 1.5 x 2^20 items; change it with
#    KEYS), because each doubling during the load moves every item, which also brings compressed pages back
memcached -u nobody -p "$PORT" -t "$THREADS" -m 32768 -o no_lru_crawler,no_lru_maintainer,hashpower=20 &
SERVER=$!
# At the end, stop the server and wait for it, so that the cgroup is empty when run_apps.py removes it
trap 'kill $SERVER; wait $SERVER' EXIT
# Wait until the server accepts connections
until (echo > /dev/tcp/127.0.0.1/"$PORT") 2>/dev/null; do sleep 0.1; done

# The client: a shell that moves itself to the root cgroup, then becomes memtier_benchmark.
# --random-data: memtier's default value is one repeated character, which compresses far better than real data
client() {
    sh -c 'echo 0 > /sys/fs/cgroup/cgroup.procs && exec "$@"' sh \
        memtier_benchmark -s 127.0.0.1 -p "$PORT" -P memcache_text \
        --key-maximum="$KEYS" --data-size=1024 --random-data --distinct-client-seed --hide-histogram "$@"
}

# load: one connection writes the keys in order, so that neighbouring keys share pages and cold keys fill whole pages
# (with several connections, their key ranges interleave); --pipeline keeps it fast without changing the order
client -t 1 -c 1 --pipeline=32 --ratio=1:0 --key-pattern=P:P --requests=allkeys
# run: 64 connections (4 threads x 16), each waiting for its answer, so that the client is not the limit up to 4
# memcached threads; standard deviation KEYS / 20: 95 % of the requests go to the middle 20 % of the keys
client -t 4 -c 16 --ratio=1:9 --key-pattern=G:G --key-stddev=$((KEYS / 20)) --requests=$((REQUESTS / 64))
