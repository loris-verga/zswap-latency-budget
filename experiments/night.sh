#!/usr/bin/env bash
# Running tonight: long baselines, then the pressure-only controller v0 (k = 1) at two targets, then the three apps
# together without a limit and with the controller. One phase after the other; a phase that fails does not stop the
# next ones, and a run already done is skipped, so the script can be started again.
# Run on the server from experiments/, as root with your HOME (campaign.py finds the workloads in ~/workloads), in tmux:
#   tmux new -s night 'sudo HOME=$HOME bash night.sh 2>&1 | tee -a ../results/night.log'
cd "$(dirname "$0")"

phase() {
    echo "=== $(date '+%F %T') campaign.py $*"
    python3 campaign.py "$@" || echo "=== $(date '+%F %T') FAILED: campaign.py $*"
}

phase long-ref
phase long-fixed
phase long-controlled --name v0-t10 --controller-options="--target 0.10 --k 1"
phase long-controlled --name v0-t25 --controller-options="--target 0.25 --k 1"
phase long-together
phase long-together --name v0-t10 --controller-options="--target 0.10 --k 1"
echo "=== $(date '+%F %T') done"
