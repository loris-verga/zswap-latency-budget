cat /sys/module/zswap/parameters/enabled      # Y means zswap is on
cat /sys/module/zswap/parameters/compressor   # should print lz4
swapon --show                                 # should list /dev/vdb, 8G