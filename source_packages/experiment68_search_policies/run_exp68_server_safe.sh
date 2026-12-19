#!/usr/bin/env bash
# Start one frozen Exp68 stage in the background and return: the search
# (run_exp68.py), then the recompilation (recompile_exp68.py). Safe to close SSH
# after EXP68_STARTED is printed. Running it again resumes where it stopped.
#   bash run_exp68_server_safe.sh pilot|formal [recompile jobs, default 4]
set -euo pipefail
STAGE="${1:?usage: run_exp68_server_safe.sh pilot|formal [recompile jobs]}"
JOBS="${2:-4}"
case "$STAGE" in pilot|formal) ;; *) echo "stage must be pilot or formal" >&2; exit 2 ;; esac
PACKAGE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export MZX_ROOT="${MZX_ROOT:-$(dirname "$PACKAGE_DIR")}"
export EXP68_ROOT="${EXP68_ROOT:-$MZX_ROOT/artifacts/v68/search_policies}"
PY="${EXP68_PYTHON:-python3}"
mkdir -p "$EXP68_ROOT/logs"
if [ ! -s "$EXP68_ROOT/$STAGE/frozen/design.json" ]; then
  echo "EXP68_NOT_FROZEN: run freeze_exp68.py --stage $STAGE first" >&2
  exit 2
fi
PID_FILE="$EXP68_ROOT/logs/$STAGE.pid"
if [ -s "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  echo "EXP68_ALREADY_RUNNING stage=$STAGE pid=$(cat "$PID_FILE")"
  exit 0
fi
LOG="$EXP68_ROOT/logs/$STAGE.log"
nohup bash -c "cd '$PACKAGE_DIR' && '$PY' run_exp68.py --artifact-root '$EXP68_ROOT' --stage $STAGE && \
  '$PY' recompile_exp68.py --artifact-root '$EXP68_ROOT' --stage $STAGE --jobs $JOBS && \
  echo EXP68-$STAGE-DONE" >> "$LOG" 2>&1 &
echo $! > "$PID_FILE"
echo "EXP68_STARTED stage=$STAGE pid=$(cat "$PID_FILE") log=$LOG"
