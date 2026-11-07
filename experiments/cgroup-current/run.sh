# Trace zswap per cgroup while stress-ng runs

# Results go to ~/results/cgroup-current/ (trace.json + cgroups.csv).
cd "$(dirname "$0")"
out=~/results/cgroup-current
mkdir -p $out

# 1. Start the trace in the background (& at the end), writing JSON to a file
sudo bpftrace -f json -o $out/trace.json trace.bt &

# Wait until bpftrace has attached its probes (the first line it writes)
until grep -qs attached_probes $out/trace.json; do sleep 0.2; done

# 2. Run the workload (in the foreground: the script waits for it to finish)
./stress.sh

# 3. Save cgroup id -> name while the cgroups still exist
echo "cgroup_id,name" > $out/cgroups.csv
find /sys/fs/cgroup -type d -printf '%i,%P\n' >> $out/cgroups.csv

# 4. Stop the trace, bpftrace then writes its histograms
sudo pkill -INT -x bpftrace
wait
sudo chown -R $USER: $out
