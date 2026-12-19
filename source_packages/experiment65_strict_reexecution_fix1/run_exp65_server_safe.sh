#!/usr/bin/env bash
# Start the frozen Exp65 fix1 run in the background and return. Safe to close SSH
# after EXP65_STARTED is printed. Running it again resumes the remaining roots.
set -euo pipefail
PACKAGE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export MZX_ROOT="${MZX_ROOT:-$(dirname "$PACKAGE_DIR")}"
EXP65_ROOT="${EXP65_ROOT:-$MZX_ROOT/artifacts/v65/strict_reexecution_fix1}"
export EXP65_ROOT
mkdir -p "$EXP65_ROOT/logs"
if [ ! -s "$EXP65_ROOT/frozen/protocol.json" ]; then
  echo "EXP65_NOT_FROZEN: run freeze_exp65.py first" >&2
  exit 2
fi
if [ -s "$EXP65_ROOT/logs/run.pid" ] && kill -0 "$(cat "$EXP65_ROOT/logs/run.pid")" 2>/dev/null; then
  echo "EXP65_ALREADY_RUNNING pid=$(cat "$EXP65_ROOT/logs/run.pid")"
  exit 0
fi
nohup python3 "$PACKAGE_DIR/run_exp65.py" --artifact-root "$EXP65_ROOT" \
  >> "$EXP65_ROOT/logs/run.stdout.log" 2>&1 &
echo $! > "$EXP65_ROOT/logs/run.pid"
echo "EXP65_STARTED pid=$(cat "$EXP65_ROOT/logs/run.pid") log=$EXP65_ROOT/logs/run.log"
