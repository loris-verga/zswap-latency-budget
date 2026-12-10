#!/usr/bin/env python3
"""Skewed: 1 GB of 4:1 compressible pages. Almost all writes go to a hot 20 %, a few to the cold 80 %,
so part of the memory can be compressed at a small cost. The amount of work is fixed: duration = slowdown.

Settings (environment): SKEW_TOUCHES (writes), SKEW_COLD (share of writes going to cold pages)."""
import os
import random

MB = 2**20
PAGE = 4096
SIZE = 1024 * MB
HOT = SIZE // PAGE // 5  # pages
COLD = SIZE // PAGE - HOT
TOUCHES = int(os.environ.get("SKEW_TOUCHES", 150_000_000))
COLD_SHARE = float(os.environ.get("SKEW_COLD", 0.005))

data = bytearray(os.urandom(PAGE // 4) + bytes(3 * PAGE // 4)) * (SIZE // PAGE)

rand = random.Random(0).random
for _ in range(TOUCHES):
    if rand() < COLD_SHARE:
        page = HOT + int(rand() * COLD)
    else:
        page = int(rand() * HOT)
    data[page * PAGE] = 1