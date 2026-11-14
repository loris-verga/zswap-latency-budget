#!/usr/bin/env python3
"""Mock application

  Workload: the application writes 1 GB of data once, then does 8M writes to pages picked at random.

With a 750 MB memory limit (memory.max), about a third of its pages do not fit in memory: they are swapped out,
either in zswap or on the swap disk. A write to one of them is a page fault, which loads the page back.

We use random writes so that the memory pressure is stable. With sequential writes, the kernel's page reclaim (its active/inactive LRU lists) would make every write miss
after the first pass,  since not all pages fit in memory.
"""
import os
import random

MB = 2**20
PAGE = 4096
PAGES = 1024 * MB // PAGE  # 1 GB
TOUCHES = 8_000_000        # amount of work: pages written

# Content of every page:
# 1024 random bytes, then zeros, so that lz4 is able to compress 3 quarters of each page
page_model = bytearray(os.urandom(PAGE // 4) + bytes(3 * PAGE // 4))

# Write every page once
data = page_model * PAGES

random.seed(0)  # the same pages in the same order at every run
for _ in range(TOUCHES):
    # first byte of a random page written, if the page was evicted, the page fault loads it back
    # (from zswap, or from the swap disk)
    data[random.randrange(0, len(data), step=PAGE)] = 1
