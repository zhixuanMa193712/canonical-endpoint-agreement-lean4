#!/usr/bin/env bash
# Start one frozen Exp70 stage in the background and return: the search
# (run_exp70.py), then the recompilation (recompile_exp70.py). Safe to close SSH
# after EXP70_STARTED is printed. Running it again resumes where it stopped.
#   bash run_exp70_server_safe.sh pilot|formal [recompile jobs, default 4]
set -euo pipefail
STAGE="${1:?usage: run_exp70_server_safe.sh pilot|formal [recompile jobs]}"
JOBS="${2:-4}"
case "$STAGE" in pilot|formal) ;; *) echo "stage must be pilot or formal" >&2; exit 2 ;; esac
PACKAGE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export MZX_ROOT="${MZX_ROOT:-$(dirname "$PACKAGE_DIR")}"
export EXP70_ROOT="${EXP70_ROOT:-$MZX_ROOT/artifacts/v70/structure_key_search}"
PY="${EXP70_PYTHON:-python3}"
mkdir -p "$EXP70_ROOT/logs"
if [ ! -s "$EXP70_ROOT/$STAGE/frozen/design.json" ]; then
  echo "EXP70_NOT_FROZEN: run freeze_exp70.py --stage $STAGE first" >&2
  exit 2
fi
PID_FILE="$EXP70_ROOT/logs/$STAGE.pid"
if [ -s "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  echo "EXP70_ALREADY_RUNNING stage=$STAGE pid=$(cat "$PID_FILE")"
  exit 0
fi
LOG="$EXP70_ROOT/logs/$STAGE.log"
nohup bash -c "cd '$PACKAGE_DIR' && '$PY' run_exp70.py --artifact-root '$EXP70_ROOT' --stage $STAGE && \
  '$PY' recompile_exp70.py --artifact-root '$EXP70_ROOT' --stage $STAGE --jobs $JOBS && \
  echo EXP70-$STAGE-DONE" >> "$LOG" 2>&1 &
echo $! > "$PID_FILE"
echo "EXP70_STARTED stage=$STAGE pid=$(cat "$PID_FILE") log=$LOG"
