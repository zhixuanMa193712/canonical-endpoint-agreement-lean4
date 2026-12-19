#!/usr/bin/env bash
# Start one Exp73 Lean step in the background and return; safe to close SSH after EXP73_STARTED.
#   bash run_exp73_server_safe.sh qualify [jobs] [starts]
#   bash run_exp73_server_safe.sh measure|run|confirm pilot|formal [jobs]
#   bash run_exp73_server_safe.sh followup twostep|push1|push2 [jobs]
# Running it again resumes where the step stopped.
set -euo pipefail
STEP="${1:?usage: see the header of run_exp73_server_safe.sh}"
PACKAGE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export MZX_ROOT="${MZX_ROOT:-$(dirname "$PACKAGE_DIR")}"
export EXP73_ROOT="${EXP73_ROOT:-$MZX_ROOT/artifacts/v73/strict_key_new_states}"
PY="${EXP73_PYTHON:-python3}"
case "$STEP" in
  qualify)
    JOBS="${2:-12}"; STARTS="${3:-16}"; NAME="qualify"
    ARGS="qualify_exp73.py --artifact-root '$EXP73_ROOT' --jobs $JOBS --starts $STARTS" ;;
  measure|run|confirm)
    STAGE="${2:?give pilot or formal}"; JOBS="${3:-12}"; NAME="$STEP-$STAGE"
    case "$STAGE" in pilot|formal) ;; *) echo "stage must be pilot or formal" >&2; exit 2 ;; esac
    ARGS="${STEP}_exp73.py --artifact-root '$EXP73_ROOT' --stage $STAGE --jobs $JOBS" ;;
  followup)
    STUDY="${2:?give twostep, push1 or push2}"; JOBS="${3:-12}"; NAME="followup-$STUDY"
    case "$STUDY" in twostep|push1|push2) ;; *) echo "study must be twostep, push1 or push2" >&2; exit 2 ;; esac
    ARGS="followup_exp73.py --artifact-root '$EXP73_ROOT' --study $STUDY --jobs $JOBS" ;;
  *) echo "step must be qualify, measure, run, confirm or followup" >&2; exit 2 ;;
esac
mkdir -p "$EXP73_ROOT/logs"
PID_FILE="$EXP73_ROOT/logs/$NAME.pid"
if [ -s "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  echo "EXP73_ALREADY_RUNNING $NAME pid=$(cat "$PID_FILE")"
  exit 0
fi
LOG="$EXP73_ROOT/logs/$NAME.out"
nohup bash -c "cd '$PACKAGE_DIR' && '$PY' $ARGS && echo EXP73-$NAME-DONE" >> "$LOG" 2>&1 &
echo $! > "$PID_FILE"
echo "EXP73_STARTED $NAME pid=$(cat "$PID_FILE") log=$LOG"
