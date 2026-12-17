#!/usr/bin/env bash
# Final pressure-only controller: proportional step, pause 60 s after strong pressure, PSI only, one global k = 2.2
# fitted on the long runs (slowdown - 1 = k x PSI / (1 - PSI)).
#   bash final.sh check   round 1 at target 10 % (~1 h 15), in this order:
#                           1. final       the expected final controller (step 3 %)
#                           2. step6       the same with a 6 % largest step (memcached comes down too slowly)
#                           3. both        the same as final, plus the pages brought back as a second signal
#                           4. skewed      held-out app: its reference, then the final controller on it
#                           5. 2 threads   DuckDB at 2 threads (k was fitted at 4): its reference, then final
#   STEP=0.06 bash final.sh   the full evaluation of the chosen step (default 0.03): 3 rounds at targets 10, 25 and
#                           5 %, plus the three apps together at 10 % (~3 h); the runs already done are skipped
#   bash final.sh backoff  the final controller (13 Dec): 6 % step, and the pause doubles after each pause in a row
#                           (60, 120, 240 s; GAP probed every ~65 s and every probe failed). 3 rounds at targets 10,
#                           25 and 5 %, together at 10 %, skewed at 10 %, and the held-out app phased (its reference,
#                           3 rounds with the backoff, 1 round without: does it lower again after a full-scan phase?)
#                           (~2 h 45)
#   bash final.sh probe    the final controller with the backoff fix (13 Dec night): the pause doubles only after a
#                           failed probe (x >= 2 within two decisions of a lowering), not after the pressure of an app
#                           that grows (phased stayed paused). Two full sets, step 6 % (probe6) then 12 % (probe12:
#                           only 3 and 6 % were tried; 12 % also raises twice as fast, phased's growth ran 2.8x
#                           slower): phased, 3 apps at 10 %, together, skewed, 25 % and 5 % (~5 h 30)
# The modes check and full are the runs of 12 Dec (no doubling: --max-pause 60); the mode backoff (13 Dec) doubled
# the pause after any x >= 2, the code no longer does that.
# One phase after the other. To stop between two runs, create the file STOP here.
# Run on the server from experiments/, as root with your HOME, in tmux:
#   tmux new -s final 'sudo HOME=$HOME bash final.sh check 2>&1 | tee -a ../results/final.log'
cd "$(dirname "$0")"
K="--k 2.2 --pause 60 --max-pause 60"

phase() {
    if [ -e STOP ]; then echo "=== $(date '+%F %T') STOP exists, not started: campaign.py $*"; return; fi
    echo "=== $(date '+%F %T') campaign.py $*"
    python3 campaign.py "$@" || echo "=== $(date '+%F %T') FAILED: campaign.py $*"
}

if [ "$1" = check ]; then
    phase long-controlled --name final-t10 --rounds 1 --controller-options="--target 0.10 $K --step 0.03"
    phase long-controlled --name step6-t10 --rounds 1 --controller-options="--target 0.10 $K --step 0.06"
    phase long-controlled --name both-t10  --rounds 1 --controller-options="--target 0.10 $K --step 0.03 --signal both"
    phase long-ref --apps skewed --rounds 1
    phase long-controlled --name final-t10 --apps skewed --rounds 1 --controller-options="--target 0.10 $K --step 0.03"
    phase long-ref --apps duckdb --threads 2 --rounds 1
    phase long-controlled --name final-t10 --apps duckdb --threads 2 --rounds 1 \
        --controller-options="--target 0.10 $K --step 0.03"
elif [ "$1" = backoff ]; then
    B="--k 2.2 --pause 60 --max-pause 240 --step 0.06"
    phase long-controlled --name backoff-t10 --controller-options="--target 0.10 $B"
    phase long-together   --name backoff-t10 --controller-options="--target 0.10 $B"
    phase long-controlled --name backoff-t10 --apps skewed --rounds 1 --controller-options="--target 0.10 $B"
    phase long-ref --apps phased --rounds 1
    phase long-controlled --name backoff-t10 --apps phased --controller-options="--target 0.10 $B"
    phase long-controlled --name step6-t10 --apps phased --rounds 1 \
        --controller-options="--target 0.10 --k 2.2 --pause 60 --max-pause 60 --step 0.06"
    phase long-controlled --name backoff-t25 --controller-options="--target 0.25 $B"
    phase long-controlled --name backoff-t5  --controller-options="--target 0.05 $B"
elif [ "$1" = probe ]; then
    for step in 0.06 0.12; do
        name=probe${step#0.}; name=${name/probe0/probe}  # probe6, probe12
        P="--k 2.2 --pause 60 --max-pause 240 --step $step"
        phase long-controlled --name "$name-t10" --apps phased --controller-options="--target 0.10 $P"
        phase long-controlled --name "$name-t10" --controller-options="--target 0.10 $P"
        phase long-together   --name "$name-t10" --controller-options="--target 0.10 $P"
        phase long-controlled --name "$name-t10" --apps skewed --rounds 1 --controller-options="--target 0.10 $P"
        phase long-controlled --name "$name-t25" --controller-options="--target 0.25 $P"
        phase long-controlled --name "$name-t5"  --controller-options="--target 0.05 $P"
    done
else
    STEP=${STEP:-0.03}
    if [ "$STEP" = 0.03 ]; then NAME=final; else NAME=step${STEP#0.0}; fi
    for t in 10 25 5; do
        target=$(printf '0.%02d' "$t")
        phase long-controlled --name "$NAME-t$t" --controller-options="--target $target $K --step $STEP"
        [ "$t" = 10 ] && phase long-together --name "$NAME-t$t" --controller-options="--target $target $K --step $STEP"
    done
fi
echo "=== $(date '+%F %T') done"
