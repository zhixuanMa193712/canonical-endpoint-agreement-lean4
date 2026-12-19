#!/usr/bin/env bash
# Start the frozen Exp66 fix1 run in the background and return. Safe to close SSH
# after EXP66_STARTED is printed. Running it again resumes the remaining roots.
set -euo pipefail
PACKAGE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export MZX_ROOT="${MZX_ROOT:-$(dirname "$PACKAGE_DIR")}"
EXP66_ROOT="${EXP66_ROOT:-$MZX_ROOT/artifacts/v66/intermediate_roots_fix1}"
export EXP66_ROOT
mkdir -p "$EXP66_ROOT/logs"
if [ ! -s "$EXP66_ROOT/frozen/protocol.json" ]; then
  echo "EXP66_NOT_FROZEN: run freeze_exp66.py first" >&2
  exit 2
fi
if [ -s "$EXP66_ROOT/logs/run.pid" ] && kill -0 "$(cat "$EXP66_ROOT/logs/run.pid")" 2>/dev/null; then
  echo "EXP66_ALREADY_RUNNING pid=$(cat "$EXP66_ROOT/logs/run.pid")"
  exit 0
fi
nohup python3 "$PACKAGE_DIR/run_exp66.py" --artifact-root "$EXP66_ROOT" \
  >> "$EXP66_ROOT/logs/run.stdout.log" 2>&1 &
echo $! > "$EXP66_ROOT/logs/run.pid"
echo "EXP66_STARTED pid=$(cat "$EXP66_ROOT/logs/run.pid") log=$EXP66_ROOT/logs/run.log"
