#!/usr/bin/env bash
# Tracing overhead: the mock application at 750M with a 100 MB zswap budget, 50 rounds without and with the trace,
set -e
cd "$(dirname "$0")"
for round in $(seq 1 "${1:-50}"); do
    sudo python3 run_apps.py "overhead/untraced-$round" --no-trace \
        --app mock-application workloads/mock_application.py 750M 100M
    sudo python3 run_apps.py "overhead/traced-$round" \
        --app mock-application workloads/mock_application.py 750M 100M
done
