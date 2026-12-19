# Experiment 66, correction fix1: roots in the middle of proofs

Exp65 measured, at 608 roots, how often two different tactics turn the same
goal into the same new state. Almost all of those roots are the first step of
a theorem. Exp66 asks whether the result holds in the middle of proofs. It
samples 352 tactic steps from the middle of proofs in the same 36 repositories
and executes the same 23-program panel at them with the Exp65 measurement
program (in this package version 2, SHA-256 `0412ad1a…`, byte-identical to the
Lean file of the Exp65 fix1 package). Only the position of the root changes, so
the comparison with the Exp65 roots at theorem starts isolates that one factor.

## Sample

| | repositories | roots per repository | step 2 | steps 3 to 5 | step 6 or later |
|---|---|---|---|---|---|
| case series | 4 | 24 | 8 | 8 | 8 |
| strict frame | 32 | 8 | 3 | 3 | 2 |

* **Steps.** Every source file of the repository that its own build compiled
  is elaborated once, and every tactic step is listed. No tactic runs.
* **Theorems.** A step can be sampled when its theorem is proved by a `by`
  block without `sorry`. The path, header and duplicate-name rules are those of
  Exp51.
* **Step shape.** The step must be a tactic in a tactic sequence: not a
  rewrite rule, a bullet or a `;`. It must have been executed once, start from
  one goal and not be the theorem's first step.
* **Step number.** The step number is the step's rank in source order among
  the theorem's tactics, bullets not counted.
* **Order and selection.** Within each stratum the steps are ordered by a
  fixed-seed SHA-256 key. One root is taken per theorem. A step is selected
  when replaying only its authored step, in a fresh Lean process, reproduces
  the original state.
* **Short strata.** A stratum with too few such steps is recorded as short
  and is not filled from another stratum.

## Correction fix1

The first execution (root `artifacts/v66/intermediate_roots`, protocol
`7f9068d1…`) used version 1 of the measurement program (`1cc8753c…`). Its
kernel check of closing proofs rejected valid proofs when a declaration of the
local context still mentioned assigned metavariables (after a `let`, or a
`have` with a stated type), when the local context or the goal had a universe
metavariable, and when the goal was data (a `Decidable` instance). Middle
roots have such contexts far more often than theorem starts: in the first root
the defect hit 47 of the 350 roots, at 38 of them the authored step, which made
those 38 roots strictly unevaluable (31 of the 38 strictly unevaluable roots of
the strict frame and 7 of the 12 of the case series).

Version 2 (`0412ad1a…`) changes only the kernel check; see the README of the
Exp65 fix1 package and `tests/KernelCases.lean`. The first root is kept
unchanged. This package executes the same 350 roots again under
`artifacts/v66/intermediate_roots_fix1`:

- **Copied from the first root.** The checkout records, the enumeration, the
  pool, the qualification rows and the frame are copied byte for byte. The
  selection used only lenient fields of the program, which version 2 leaves
  unchanged, so the roots are the same.
- **The start arm.** It is read from the Exp65 fix1 export, made with the same
  program. The freeze checks that this export is the fix1 of the first Exp65
  root, has the Exp65 frame and passed its audit and fix1 comparison, and
  records its hash.
- **The same protocol otherwise.** The panels, the strict rule, the analysis
  plan, the seeds and the resources are those of the first protocol; the freeze
  refuses otherwise.
- **Comparison.** After the run, `compare_fix1.py` compares every row with the
  first root's row. The only differences allowed are the kernel fields of
  branches whose first-root kernel check failed, and what follows from them.
  The audit fails if there is any other difference.

## Requirements

- `/home/music/mzz/MZX` with this package unzipped into
  `MZX/experiment66_intermediate_roots_fix1`. The first package stays where it is.
- The first root `MZX/artifacts/v66/intermediate_roots`, complete, and the
  Exp65 checkouts it used. Nothing is cloned or rebuilt.
- `MZX/exports/experiment65_strict_reexecution_fix1_results.zip`, from the
  Exp65 fix1 package. Run the Exp65 fix1 package first.

## Run order

All commands run from `/home/music/mzz/MZX`.

```bash
cd /home/music/mzz/MZX
source ~/mzz/MZX/exp_env.sh
export MZX_ROOT=/home/music/mzz/MZX
export EXP66_ROOT=$MZX_ROOT/artifacts/v66/intermediate_roots_fix1
P=$MZX_ROOT/experiment66_intermediate_roots_fix1

# 0. Static tests (seconds)
python3 $P/tests/test_exp66_static.py

# 1. The fix1 root, copied from the first root (seconds; refuses if it exists)
python3 $P/make_fix1_root.py

# 2. Preflight: unit tests, kernel tests, enumeration test, pilot at the spare roots (minutes)
python3 $P/preflight_exp66.py --jobs 12

# 3. Freeze (refuses unless step 2 passed and the Exp65 fix1 export checks out)
python3 $P/freeze_exp66.py

# 4. Formal run in the background (about 20 minutes with 12 jobs)
bash $P/run_exp66_server_safe.sh

# 5. After the run: analysis, comparison with the first root, audit, export
python3 $P/analyze_exp66.py
python3 $P/compare_fix1.py
python3 $P/audit_exp66.py --artifact-root $EXP66_ROOT --exp65-results $MZX_ROOT/exports/experiment65_strict_reexecution_fix1_results.zip
python3 $P/export_exp66.py
```

Step 2 must report `"preflight_passed": true`, with `kernel_tests_passed`
true. Step 5 must report `"only_expected_differences": true` and
`"audit_passed": true`. If one of them is false, stop and send
`comparison/fix1_comparison.json` or `audit/audit.json`.

## Monitor

```bash
export EXP66_ROOT=/home/music/mzz/MZX/artifacts/v66/intermediate_roots_fix1
date
pgrep -af '[e]numerate_exp66|[q]ualify_exp66|[p]reflight_exp66|[r]un_exp66|[l]ake env lean' | cut -c1-150 | head
tail -n 5 $EXP66_ROOT/logs/run.log 2>/dev/null
cat $EXP66_ROOT/execution/progress.json 2>/dev/null
free -g; df -h $EXP66_ROOT
```

## Rules after freezing

As in Exp65.

- **One attempt per root.** A claim is written before a root starts. A claim
  without a row at restart is recorded as interrupted and is not retried.
- **Killed processes.** A root whose Lean process was killed by a signal is
  executed once more, after the parallel pass, with no other root running.
  Timeouts and every other outcome are final.
- **Fixes after freezing.** If a defect in the execution or recording code is
  found, the existing artifact root is kept unchanged. The fixed package is
  frozen again under a new root, for example
  `EXP66_ROOT=$MZX_ROOT/artifacts/v66/intermediate_roots_fix1`.
- **What never changes.** The pool, the roots, the panel and the strict rule
  do not change.

## What to send back

`MZX/exports/experiment66_intermediate_roots_fix1_results.zip` and its
`.sha256` file. The export of the first root is not touched. The fix1 export is
part of the comparison of Exp67, so keep it in `MZX/exports/`.
