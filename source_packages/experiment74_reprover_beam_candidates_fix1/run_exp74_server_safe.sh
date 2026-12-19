#!/usr/bin/env bash
# Start the frozen Exp74 run in the background and return. Safe to close SSH
# after EXP74_STARTED is printed. Running it again resumes the remaining roots.
set -euo pipefail
PACKAGE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export MZX_ROOT="${MZX_ROOT:-$(dirname "$PACKAGE_DIR")}"
EXP74_ROOT="${EXP74_ROOT:-$MZX_ROOT/artifacts/v74/reprover_beam_candidates}"
export EXP74_ROOT
mkdir -p "$EXP74_ROOT/logs"
if [ ! -s "$EXP74_ROOT/frozen/protocol.json" ]; then
  echo "EXP74_NOT_FROZEN: run freeze_exp74.py first" >&2
  exit 2
fi
if [ -s "$EXP74_ROOT/logs/run.pid" ] && kill -0 "$(cat "$EXP74_ROOT/logs/run.pid")" 2>/dev/null; then
  echo "EXP74_ALREADY_RUNNING pid=$(cat "$EXP74_ROOT/logs/run.pid")"
  exit 0
fi
nohup python3 "$PACKAGE_DIR/run_exp74.py" --artifact-root "$EXP74_ROOT" \
  >> "$EXP74_ROOT/logs/run.stdout.log" 2>&1 &
echo $! > "$EXP74_ROOT/logs/run.pid"
echo "EXP74_STARTED pid=$(cat "$EXP74_ROOT/logs/run.pid") log=$EXP74_ROOT/logs/run.log"
