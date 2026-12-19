#!/usr/bin/env bash
# Start the frozen Exp67 run in the background and return. Safe to close SSH
# after EXP67_STARTED is printed. Running it again resumes the remaining roots.
set -euo pipefail
PACKAGE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export MZX_ROOT="${MZX_ROOT:-$(dirname "$PACKAGE_DIR")}"
EXP67_ROOT="${EXP67_ROOT:-$MZX_ROOT/artifacts/v67/model_candidates}"
export EXP67_ROOT
mkdir -p "$EXP67_ROOT/logs"
if [ ! -s "$EXP67_ROOT/frozen/protocol.json" ]; then
  echo "EXP67_NOT_FROZEN: run freeze_exp67.py first" >&2
  exit 2
fi
if [ -s "$EXP67_ROOT/logs/run.pid" ] && kill -0 "$(cat "$EXP67_ROOT/logs/run.pid")" 2>/dev/null; then
  echo "EXP67_ALREADY_RUNNING pid=$(cat "$EXP67_ROOT/logs/run.pid")"
  exit 0
fi
nohup python3 "$PACKAGE_DIR/run_exp67.py" --artifact-root "$EXP67_ROOT" \
  >> "$EXP67_ROOT/logs/run.stdout.log" 2>&1 &
echo $! > "$EXP67_ROOT/logs/run.pid"
echo "EXP67_STARTED pid=$(cat "$EXP67_ROOT/logs/run.pid") log=$EXP67_ROOT/logs/run.log"
