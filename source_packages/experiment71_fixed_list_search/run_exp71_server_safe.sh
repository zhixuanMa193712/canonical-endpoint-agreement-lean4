#!/usr/bin/env bash
# Start one frozen Exp71 stage in the background and return: the search
# (run_exp71.py), then the recompilation (recompile_exp71.py). Safe to close SSH
# after EXP71_STARTED is printed. Running it again resumes where it stopped.
#   bash run_exp71_server_safe.sh pilot|formal [recompile jobs, default 4]
set -euo pipefail
STAGE="${1:?usage: run_exp71_server_safe.sh pilot|formal [recompile jobs]}"
JOBS="${2:-4}"
case "$STAGE" in pilot|formal) ;; *) echo "stage must be pilot or formal" >&2; exit 2 ;; esac
PACKAGE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export MZX_ROOT="${MZX_ROOT:-$(dirname "$PACKAGE_DIR")}"
export EXP71_ROOT="${EXP71_ROOT:-$MZX_ROOT/artifacts/v71/fixed_list_search}"
PY="${EXP71_PYTHON:-python3}"
mkdir -p "$EXP71_ROOT/logs"
if [ ! -s "$EXP71_ROOT/$STAGE/frozen/design.json" ]; then
  echo "EXP71_NOT_FROZEN: run freeze_exp71.py --stage $STAGE first" >&2
  exit 2
fi
PID_FILE="$EXP71_ROOT/logs/$STAGE.pid"
if [ -s "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  echo "EXP71_ALREADY_RUNNING stage=$STAGE pid=$(cat "$PID_FILE")"
  exit 0
fi
LOG="$EXP71_ROOT/logs/$STAGE.log"
nohup bash -c "cd '$PACKAGE_DIR' && '$PY' run_exp71.py --artifact-root '$EXP71_ROOT' --stage $STAGE && \
  '$PY' recompile_exp71.py --artifact-root '$EXP71_ROOT' --stage $STAGE --jobs $JOBS && \
  echo EXP71-$STAGE-DONE" >> "$LOG" 2>&1 &
echo $! > "$PID_FILE"
echo "EXP71_STARTED stage=$STAGE pid=$(cat "$PID_FILE") log=$LOG"
