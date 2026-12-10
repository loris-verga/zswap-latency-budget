#!/usr/bin/env bash
# The skewed application without and with the controller (5 % target, PSI scale 0.5), 5 rounds each, not traced.
# Run in the VM; results in results/ctrl/scale05/{base,5pct}-<round>/
set -e
cd "$(dirname "$0")"

for i in 1 2 3 4 5; do
    sudo env SKEW_TOUCHES=600000000 python3 run_apps.py "ctrl/scale05/base-$i" --no-trace \
        --app skewed workloads/skewed_application.py max max
    sudo env SKEW_TOUCHES=600000000 python3 run_apps.py "ctrl/scale05/5pct-$i" --no-trace \
        --controller="--target-slowdown 0.05 --psi-scale 0.5" \
        --app skewed workloads/skewed_application.py max max
done
