#!/usr/bin/env python3
"""DuckDB running the TPC-H queries on an in-memory database.
  1. generation: the TPC-H tables, generated in memory (scale factor DUCK_SF)
  2. queries:    the 22 TPC-H queries, DUCK_ROUNDS times, with DUCK_THREADS threads
The queries are a fixed amount of work: their time, printed on the last line ("queries: ... s"), measures the
slowdown. The generation is excluded.
"""
import os
import time

import duckdb

SF = float(os.environ.get("DUCK_SF", "1"))  # TPC-H scale factor: size of the tables (1: about 1.6 GB in memory)
THREADS = int(os.environ.get("DUCK_THREADS", "4"))  # threads DuckDB runs the queries with
ROUNDS = int(os.environ.get("DUCK_ROUNDS", "60"))  # how many times the 22 queries run

con = duckdb.connect()  # in memory
con.execute(f"SET threads = {THREADS}")
# By default DuckDB limits itself to 80 % of the memory it detects, which in a cgroup is the cgroup's memory.max, and
# writes data to temporary files on disk beyond that. The limit is set out of reach, so that only the kernel (reclaim,
# zswap) decides what leaves the RAM
con.execute("SET memory_limit = '1TB'")
con.execute("LOAD tpch")  # installed beforehand (README), so that no run downloads it
print(f"duckdb {duckdb.__version__}: sf={SF:g} threads={THREADS} rounds={ROUNDS}", flush=True)

start = time.monotonic()
con.execute(f"CALL dbgen(sf = {SF})")
print(f"generation: {time.monotonic() - start:.2f} s", flush=True)

start = time.monotonic()
for _ in range(ROUNDS):
    for q in range(1, 23):
        con.execute(f"PRAGMA tpch({q})").fetchall()  # fetch the result, so that the query runs to the end
print(f"queries: {time.monotonic() - start:.2f} s", flush=True)
