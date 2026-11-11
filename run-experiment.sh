#!/usr/bin/env bash
# To be run from the host, while the VM runs (x86 or arm64)
# Usage: ./run-experiment.sh cgroup-owner
set -e
cd "$(dirname "$0")"
name=$1
[ -n "$name" ] && [ -d "experiments/$name" ] || { echo "usage: $0 <$(ls experiments | paste -sd '|')>"; exit 1; }

# copy the folder experiments into the VM
scp -q -P 2222 -r experiments advos@localhost:
# run the experiment in the VM
ssh -p 2222 advos@localhost "experiments/$name/run.sh"
# Copy the results folder back to the host
scp -q -P 2222 -r advos@localhost:results/$name results/
