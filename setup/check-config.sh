#!/usr/bin/env bash
# Check that the VM is ready for the experiments. Runs inside the VM, from the host:
#   ssh -p 2222 advos@localhost bash < setup/check-config.sh
echo "kernel:     $(uname -r)"                                      # should print 7.1.0 
echo "zswap:      $(cat /sys/module/zswap/parameters/enabled)"      # Y means zswap is on
echo "compressor: $(cat /sys/module/zswap/parameters/compressor)"   # should print lz4
echo "shrinker:   $(cat /sys/module/zswap/parameters/shrinker_enabled)"   # N means zswap's shrinker is off
echo "mglru:      $(cat /sys/kernel/mm/lru_gen/enabled 2>/dev/null || echo 'not built')"   # not built: classic LRU lists
echo "btf:        $(ls /sys/kernel/btf/vmlinux)"                    # kernel types, needed by trace.bt to read kernel structs
swapon --show                                                       # should list /dev/vdb, 8G
