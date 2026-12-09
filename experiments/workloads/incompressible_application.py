#!/usr/bin/env python3
"""Incompressible: random access like the mock application, but every page is random bytes.
Compression saves almost no RAM, so every eviction is pure CPU cost."""
import os
import random

MB = 2**20
PAGE = 4096
PAGES = 1024 * MB // PAGE
TOUCHES = 8_000_000

data = bytearray(os.urandom(PAGE) * PAGES)  # random content, cannot be compressed much

random.seed(0)
for _ in range(TOUCHES):
    data[random.randrange(0, len(data), step=PAGE)] = 1