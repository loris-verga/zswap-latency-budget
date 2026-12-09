#!/usr/bin/env bash
# Tracing overhead: the mock application at 750M with a 100 MB zswap budget, ROUNDS rounds without and with the trace,
# alternated: bash experiments/overhead.sh [ROUNDS]
# 50 rounds (the default) in the laptop VM; 5 on zswap_s.
set -e
cd "$(dirname "$0")"
for round in $(seq 1 "${1:-50}"); do
    sudo python3 run_apps.py "overhead/untraced-$round" --no-trace \
        --app mock-application workloads/mock_application.py 750M 100M
    sudo python3 run_apps.py "overhead/traced-$round" \
        --app mock-application workloads/mock_application.py 750M 100M
done
