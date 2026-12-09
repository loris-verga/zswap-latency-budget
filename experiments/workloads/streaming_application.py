#!/usr/bin/env python3
"""Streaming: sweeps through its 1 GB in order, writing one byte per page. Pages compress 4:1.
Sequential sweeps larger than memory.max make the LRU evict each page just before it is used again,
so nearly every write is a page fault."""
import os

MB = 2**20
PAGE = 4096
PAGES = 1024 * MB // PAGE
SWEEPS = 20  # tune so the run takes about 40 s, like the mock

page_model = bytearray(os.urandom(PAGE // 4) + bytes(3 * PAGE // 4))  # 4:1 compressible
data = page_model * PAGES

for _ in range(SWEEPS):
    for offset in range(0, len(data), PAGE):
        data[offset] = 1