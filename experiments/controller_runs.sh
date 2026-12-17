#!/usr/bin/env bash
# Runs of the controller evaluation (report, Part II): the long baselines, the final controller at three targets,
# alone, together and on the two synthetic apps, and the variant with the pages brought back as a second input.
# Results in results/campaign/long/; analysis in analysis/controller.ipynb. About 9 h in total.
# Run on the server from experiments/, as root with your HOME (campaign.py finds the workloads in ~/workloads), in tmux:
#   tmux new -s ctrl 'sudo HOME=$HOME bash controller_runs.sh 2>&1 | tee -a ../results/controller_runs.log'
# A run whose run.csv exists is skipped, so the script can be started again. To stop between two phases, create the
# file STOP here. Every option of controller.py can be changed in FINAL (see controller.py --help).
cd "$(dirname "$0")" || exit 1

# The final controller. Its runs are named "probe12" (the name used in our results, kept so that they match).
FINAL="--k 2.2 --step 0.12 --pause 60 --max-pause 240"
NAME=probe12

phase() {
    if [ -e STOP ]; then echo "=== $(date '+%F %T') STOP exists, not started: campaign.py $*"; return; fi
    echo "=== $(date '+%F %T') campaign.py $*"
    python3 campaign.py "$@" || echo "=== $(date '+%F %T') FAILED: campaign.py $*"
}

# 1. Baselines: no limit (3 apps, then the synthetic apps once), fixed limits, the 3 apps together without limits
phase long-ref
phase long-ref --apps phased,skewed --rounds 1
phase long-fixed
phase long-together

# 2. The final controller: targets 5, 10 and 25 %, together at 10 %, the synthetic apps at 10 %
for t in 05 10 25; do
    phase long-controlled --name "$NAME-t${t#0}" --controller-options="--target 0.$t $FINAL"
done
phase long-together --name "$NAME-t10" --controller-options="--target 0.10 $FINAL"
phase long-controlled --name "$NAME-t10" --apps phased,skewed --controller-options="--target 0.10 $FINAL"

# 3. Second input: PSI and the pages brought back per second (--signal both), target 10 %
phase long-controlled --name "$NAME-both-t10" --controller-options="--target 0.10 $FINAL --signal both"

echo "=== $(date '+%F %T') done"
