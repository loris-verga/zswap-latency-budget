#!/usr/bin/env python3
"""Phased: a held-out app whose memory use changes during the run, to test the controller where none of the three
apps does (they keep one behaviour for the whole run). 1 GB of 4:1 compressible pages, in 16 chunks of 64 MB, one
thread, fixed work in each phase (the duration of the run is its performance; each phase prints its own):
  1. grow   add the chunks one by one, each followed by random writes over all the memory so far: a working set
            that grows (the controller must raise memory.high fast enough)
  2. hot    random writes to the first 20 % only: 80 % is cold (the controller should lower memory.high)
  3. scan   read the whole GB again and again: nothing is cold, as GAP (the controller must raise, then pause)
  4. hot2   random writes to the last 20 % only: memory is cold again (does the controller lower it again, after
            its pauses?), and the hot set is pages that 'hot' left cold

Settings (environment): PH_GROW (writes after each chunk), PH_HOT, PH_SCAN (passes over the GB), PH_HOT2. The
defaults aim at about 40, 60, 60 and 85 s on the server (from a Mac run: 6.7 M writes/s, 0.6 s per pass; the server
is about 2x slower)."""
import os
import random
import time

MB = 2**20
PAGE = 4096
CHUNK = 64 * MB
CHUNKS = 16
PER_CHUNK = CHUNK // PAGE  # pages
PAGES = CHUNKS * PER_CHUNK
GROW = int(os.environ.get("PH_GROW", 8_000_000))
HOT = int(os.environ.get("PH_HOT", 200_000_000))
SCAN = int(os.environ.get("PH_SCAN", 50))
HOT2 = int(os.environ.get("PH_HOT2", 300_000_000))

rand = random.Random(0).random
chunks = []


def writes(count, first, pages):
    """count writes, each to the first byte of a random page among pages first .. first + pages - 1."""
    for _ in range(count):
        page = first + int(rand() * pages)
        chunks[page // PER_CHUNK][page % PER_CHUNK * PAGE] = 1


def phase(name, work):
    start = time.monotonic()
    work()
    print(f"phase {name}: {time.monotonic() - start:.2f} s", flush=True)


def grow():
    for _ in range(CHUNKS):
        chunks.append(bytearray(os.urandom(PAGE // 4) + bytes(3 * PAGE // 4)) * PER_CHUNK)
        writes(GROW, 0, len(chunks) * PER_CHUNK)


def scan():
    for _ in range(SCAN):
        for chunk in chunks:
            chunk.count(7)  # reads every byte of the chunk


begin = time.monotonic()
phase("grow", grow)
phase("hot", lambda: writes(HOT, 0, PAGES // 5))
phase("scan", scan)
phase("hot2", lambda: writes(HOT2, PAGES - PAGES // 5, PAGES // 5))
print(f"total: {time.monotonic() - begin:.2f} s", flush=True)
