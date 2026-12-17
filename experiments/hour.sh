#!/usr/bin/env bash
# Kept for the record (Loris's v1 test): --pages-target was replaced by --page-cost-us (fitted), so this script no longer runs as is.
# One-hour test of the controller rule v1 (controller-plan.md): the variants PSI and PSI + pages, at the PSI target
# of v0's runs at 1.10x (9.1 %), on GAP and DuckDB alone (2 rounds), then on the three apps together (1 round).
# One phase after the other; a run already done is skipped, so the script can be started again. To stop it between
# two runs, create the file STOP in this folder (and remove it before the next start).
# Run on the server from experiments/, in tmux:
#   tmux new -d -s hour 'bash hour.sh 2>&1 | tee -a ../results/hour.log'
cd "$(dirname "$0")"
PSI="--target 0.10 --k 1 --pause 60"
BOTH="$PSI --signal both --pages-target 20000"

phase() {
    if [ -e STOP ]; then echo "=== $(date '+%F %T') STOP exists, not started: campaign.py $*"; return; fi
    echo "=== $(date '+%F %T') campaign.py $*"
    python3 campaign.py "$@" || echo "=== $(date '+%F %T') FAILED: campaign.py $*"
}

phase long-controlled --name v1-psi-p9  --apps gap,duckdb --rounds 2 --controller-options="$PSI"
phase long-controlled --name v1-both-p9 --apps gap,duckdb --rounds 2 --controller-options="$BOTH"
phase long-together   --name v1-psi-p9  --rounds 1 --controller-options="$PSI"
phase long-together   --name v1-both-p9 --rounds 1 --controller-options="$BOTH"
echo "=== $(date '+%F %T') done"
