#!/usr/bin/env bash
# Start one Exp69 Lean step in the background and return; safe to close SSH after EXP69_STARTED.
#   bash run_exp69_server_safe.sh replay|run|confirm pilot|formal [parallel processes, default 12]
# Running it again resumes where the step stopped.
set -euo pipefail
STEP="${1:?usage: run_exp69_server_safe.sh replay|run|confirm pilot|formal [jobs]}"
STAGE="${2:?usage: run_exp69_server_safe.sh replay|run|confirm pilot|formal [jobs]}"
JOBS="${3:-12}"
case "$STEP" in replay) SCRIPT=replay_exp69.py ;; run) SCRIPT=run_exp69.py ;; confirm) SCRIPT=confirm_exp69.py ;;
  *) echo "step must be replay, run or confirm" >&2; exit 2 ;; esac
case "$STAGE" in pilot|formal) ;; *) echo "stage must be pilot or formal" >&2; exit 2 ;; esac
PACKAGE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export MZX_ROOT="${MZX_ROOT:-$(dirname "$PACKAGE_DIR")}"
export EXP69_ROOT="${EXP69_ROOT:-$MZX_ROOT/artifacts/v69/key_continuation_fix1}"
PY="${EXP69_PYTHON:-python3}"
mkdir -p "$EXP69_ROOT/logs"
PID_FILE="$EXP69_ROOT/logs/$STEP-$STAGE.pid"
if [ -s "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  echo "EXP69_ALREADY_RUNNING step=$STEP stage=$STAGE pid=$(cat "$PID_FILE")"
  exit 0
fi
LOG="$EXP69_ROOT/logs/$STEP-$STAGE.out"
nohup bash -c "cd '$PACKAGE_DIR' && '$PY' $SCRIPT --artifact-root '$EXP69_ROOT' --stage $STAGE --jobs $JOBS && echo EXP69-$STEP-$STAGE-DONE" \
  >> "$LOG" 2>&1 &
echo $! > "$PID_FILE"
echo "EXP69_STARTED step=$STEP stage=$STAGE pid=$(cat "$PID_FILE") log=$LOG"
