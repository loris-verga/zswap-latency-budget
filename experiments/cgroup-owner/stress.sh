# Tracing test 1: 
# Run stress-ng in a cgroup limited to 512 MB while it uses 1 GB,
# so the kernel has to push its pages into zswap.

# Create a cgroup called "test" and limit its memory to 512 MB
sudo mkdir -p /sys/fs/cgroup/test
echo 512M | sudo tee /sys/fs/cgroup/test/memory.max

# Move a shell into the cgroup, then start stress-ng there in the background:
# 1 worker using 1 GB for 30 seconds
sudo sh -c 'echo $$ > /sys/fs/cgroup/test/cgroup.procs && exec stress-ng --vm 1 --vm-bytes 1G --vm-keep --timeout 30s' &

# While it runs: how much of the cgroup's memory is compressed in zswap
# (zswap = compressed size in bytes, zswapped = original size in bytes)
sleep 15
grep -E '^zswap' /sys/fs/cgroup/test/memory.stat

# Wait for stress-ng to finish
wait
