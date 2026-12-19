#!/usr/bin/env bash
# Exp73 from the checks to the export as one background chain.
#
#   nohup bash run_exp73_chain.sh > "$MZX_ROOT/exp73_chain.out" 2>&1 &
#
# It runs the steps of README_SERVER.md in order and checks their gates in code.
# - The pilot must pass its gate (pilot_go); otherwise the chain stops before the formal roots.
# - The formal stage takes 16 theorems per repository. When the pilot projects fewer than 300
#   states with strict pairs, it takes 24, after qualifying up to 24 (the rule of the README).
# - The export runs only when the audit passed.
# Started again, it skips the steps that are done and resumes the others. Every Lean step runs
# a second pass when the first leaves jobs open. The last line is EXP73-CHAIN-DONE or
# EXP73-CHAIN-STOP with the reason.
set -uo pipefail
PKG="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export MZX_ROOT="${MZX_ROOT:-$(dirname "$PKG")}"
export EXP73_ROOT="${EXP73_ROOT:-$MZX_ROOT/artifacts/v73/strict_key_new_states}"
export EXP65_ROOT="${EXP65_ROOT:-$MZX_ROOT/artifacts/v65/strict_reexecution}"
PY="${EXP73_PYTHON:-python3}"
V="${EXP73_GENERATOR_PYTHON:-$MZX_ROOT/exp67_env/bin/python}"
JOBS="${EXP73_JOBS:-12}"
R="$EXP73_ROOT"
EXPORT="$MZX_ROOT/exports/experiment73_strict_key_new_states_results.zip"
mkdir -p "$R/logs"
cd "$PKG" || exit 1

say() { echo "[$(date '+%F %T')] $*"; }
stop() { say "EXP73-CHAIN-STOP $*"; exit 1; }

exec 9>"$R/logs/chain.lock"
flock -n 9 || stop "another Exp73 chain is running"

# json FILE EXPR: prints EXPR evaluated on the JSON object v of FILE (plain python3, standard library).
json() { python3 -I -c 'import json, sys
v = json.load(open(sys.argv[1], encoding="utf-8"))
print(eval(sys.argv[2], {"v": v}))' "$1" "$2" 2>/dev/null; }
# is_true FILE KEY: the value at KEY (dotted) is true.
is_true() { [ -f "$1" ] && [ "$(json "$1" "v.get('$2') is True")" = "True" ]; }

run() {  # run LABEL CMD...: one run; the chain stops when it fails
  local label="$1"; shift
  say "START $label"
  "$@"
  local code=$?
  [ "$code" -eq 0 ] || stop "$label exited with $code"
  say "DONE $label"
}

once() {  # once LABEL OUTPUT CMD...: skipped when OUTPUT exists (the write-once steps)
  local label="$1" out="$2"; shift 2
  if [ -e "$out" ]; then say "SKIP $label (done)"; return; fi
  run "$label" "$@"
  [ -e "$out" ] || stop "$label did not write $out"
}

resume() {  # resume LABEL SUMMARY KEY CMD...: skipped when complete; a second pass if the first is not
  local label="$1" summary="$2" key="$3"; shift 3
  if is_true "$summary" "$key"; then say "SKIP $label (complete)"; return; fi
  local attempt code
  for attempt in 1 2; do
    say "START $label (pass $attempt)"
    "$@"
    code=$?
    if is_true "$summary" "$key"; then say "DONE $label"; return; fi
    say "$label: pass $attempt ended with code $code and is not complete"
  done
  stop "$label is not complete after two passes"
}

generate() {  # generate STAGE WHAT (GPU)
  resume "generate $1 $2" "$R/generation/$1/$2_receipt.json" complete \
    "$V" generate_exp73.py --artifact-root "$R" --stage "$1" --what "$2"
}

qualified_for() {  # qualified_for N: a finished qualification that reached N theorems per repository
  [ -f "$R/qualification/summary.json" ] && \
    [ "$(json "$R/qualification/summary.json" "v.get('complete') is True and v.get('starts_per_repository', 0) >= $1")" = "True" ]
}

stage() {  # stage pilot|formal: generation, measurement, pairs, anchors, freeze and run of one stage
  local s="$1"
  generate "$s" roots
  resume "measure $s" "$R/measure/$s/summary.json" execution_complete \
    "$PY" measure_exp73.py --artifact-root "$R" --stage "$s" --jobs "$JOBS"
  once "pairs $s" "$R/frame/$s/pairs_receipt.json" "$PY" build_exp73_pairs.py --artifact-root "$R" --stage "$s"
  generate "$s" anchors
  once "freeze $s" "$R/frozen/$s/design.json" "$PY" freeze_exp73.py --artifact-root "$R" --stage "$s"
  resume "run $s" "$R/execution/$s/summary.json" execution_complete \
    "$PY" run_exp73.py --artifact-root "$R" --stage "$s" --jobs "$JOBS"
}

say "EXP73-CHAIN-START root=$R jobs=$JOBS generator=$V"

# 0. Tests and inputs
run "static tests" "$PY" tests/test_exp73_static.py
run "fake pipeline" "$PY" tests/fake_pipeline/harness.py
run "archives" "$PY" -c 'import experiment73_protocol as p
for k in p.ARCHIVES:
    print(k, p.find_archive(k))
m = p.MODEL_ROOT / p.GENERATION_MODEL
assert m.is_dir(), f"model folder missing: {m}"
print("model", m)'
if [ "${EXP73_SKIP_GPU_CHECK:-0}" != "1" ]; then
  run "generator environment" "$V" -c 'import torch, transformers
assert torch.cuda.is_available(), "no GPU visible"
print(torch.__version__, transformers.__version__, torch.cuda.get_device_name(0))'
fi

# 1-2. Checkouts and pool
if is_true "$R/environment/preparation.json" verification_complete; then
  say "SKIP verify checkouts (done)"
else
  run "verify checkouts" "$PY" verify_exp73_checkouts.py --artifact-root "$R"
  is_true "$R/environment/preparation.json" verification_complete || stop "not every Exp65 checkout was verified"
fi
once "pool" "$R/pool/receipt.json" "$PY" build_exp73_pool.py --artifact-root "$R"

# 3-11. Qualification and pilot
if [ ! -e "$R/frame/pilot/receipt.json" ] && ! qualified_for 16; then
  run "qualify (16 per repository)" "$PY" qualify_exp73.py --artifact-root "$R" --jobs "$JOBS" --starts 16
  qualified_for 16 || stop "the qualification did not finish"
fi
once "pilot roots" "$R/frame/pilot/receipt.json" "$PY" freeze_exp73_roots.py --artifact-root "$R" --stage pilot
stage pilot
once "analyze pilot" "$R/analysis/pilot/summary.json" "$PY" analyze_exp73.py --artifact-root "$R" --stage pilot
is_true "$R/analysis/pilot/summary.json" pilot_go || stop "the pilot did not pass its gate; send exp73_chain.out"

# 12. Formal roots: 16 per repository, or 24 when the pilot projects too few states
if [ -e "$R/frame/formal/receipt.json" ]; then
  say "SKIP formal roots (done)"
else
  P="$R/analysis/pilot/summary.json"
  EST="$(json "$P" "(v.get('expected_formal') or {}).get('states_with_strict_pairs_estimate')")"
  MIN="$(json "$P" "(v.get('expected_formal') or {}).get('information_min_states')")"
  case "$EST" in ''|None) stop "the pilot gives no projection of the formal states" ;; esac
  STARTS="$(python3 -I -c 'import sys; print(16 if float(sys.argv[1]) >= float(sys.argv[2]) else 24)' "$EST" "$MIN")"
  say "projected states with strict pairs at 16 per repository: $EST (minimum $MIN); formal stage takes $STARTS"
  if ! qualified_for "$STARTS"; then
    run "qualify ($STARTS per repository)" "$PY" qualify_exp73.py --artifact-root "$R" --jobs "$JOBS" --starts "$STARTS"
    qualified_for "$STARTS" || stop "the qualification did not finish"
  fi
  once "formal roots" "$R/frame/formal/receipt.json" \
    "$PY" freeze_exp73_roots.py --artifact-root "$R" --stage formal --starts "$STARTS"
fi

# 13-20. Formal stage, confirmation, analysis
stage formal
resume "confirm formal" "$R/confirm/formal/summary.json" complete \
  "$PY" confirm_exp73.py --artifact-root "$R" --stage formal --jobs "$JOBS"
once "analyze formal" "$R/analysis/formal/summary.json" "$PY" analyze_exp73.py --artifact-root "$R" --stage formal

# 21. Follow-ups
for STUDY in twostep push1 push2; do
  resume "follow-up $STUDY" "$R/followup/$STUDY/summary.json" complete \
    "$PY" followup_exp73.py --artifact-root "$R" --study "$STUDY" --jobs "$JOBS"
done
once "analyze follow-ups" "$R/analysis/followups/summary.json" "$PY" analyze_exp73.py --artifact-root "$R" --followups

# 22. Audit and export (the root is left alone once it is exported)
if [ -e "$EXPORT" ]; then
  say "SKIP audit and export (done)"
else
  run "audit" "$PY" audit_exp73.py --artifact-root "$R"
  is_true "$R/audit/audit.json" audit_passed || stop "the audit failed; nothing was exported; send exp73_chain.out"
  once "export" "$EXPORT" "$PY" export_exp73.py --artifact-root "$R"
fi
say "EXP73-CHAIN-DONE $EXPORT"
