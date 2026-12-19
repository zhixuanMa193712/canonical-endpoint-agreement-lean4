# Experiment 65, correction fix1: strict re-execution of the 608 roots

Exp65 executes the 96 roots of the case series and the 512 roots of the strict
frame again, with the archived 23-program panel, in one fresh Lean process per
root. Every branch is executed three times in that process:

| Run | Options | Purpose |
|---|---|---|
| lenient | the Exp51 path, copied verbatim | must reproduce every archived record |
| lenient audit | the same options, with the message log and the proof term recorded | shows which archived successes used the theorem itself, `sorry`, or error recovery |
| strict | environment from before the declaration's command, error recovery off, elaboration errors not turned into `sorry` | the stricter success rule |

A branch succeeds strictly if it succeeds under the archived rule, the strict
run returns without an exception, no error-severity message is logged, the
proof term contains no `sorryAx` and refers neither to the declaration's
constant nor to its recursive placeholder, and, when no goal remains, the
proof passes the kernel check. A root is strictly evaluable if the authored
step succeeds strictly and reaches the original endpoint. When the recovered
goal mentions a constant created inside the declaration's own command (for
example `foo.match_1`), the strict run uses the command environment instead
and the row records `env_before_available = false`.

Archived inputs are read, never modified. Textual keys use the manuscript's
normalizer; the over-escaped normalizer of the Exp51 lineage is used only to
compare with the archived text records.

## Correction fix1

The first execution (root `artifacts/v65/strict_reexecution`, protocol
`e0996d70…`) used version 1 of the measurement program (`1cc8753c…`). Its
kernel check of closing proofs rejected valid proofs in three situations:

- a declaration of the local context still mentions assigned metavariables,
  for example after `let b := a` or `have h : a = a := rfl`;
- the local context or the goal has a universe metavariable, for example
  `α : Type ?u` of an auto-bound implicit inside a theorem header;
- the goal is data, for example a `Decidable` instance.

The kernel then reported `declaration has metavariables`, `type of theorem …
is not a proposition` or `proof term has metavariables`, and the branch failed
the strict rule. In the first Exp65 root this happened at one strict-frame root
(`Vector.append_get`, the authored `omega` and the candidate `exact?`); in the
first Exp66 root at 47 roots, at 38 of them in the authored step.

Version 2 (`0412ad1a…`) instantiates the assigned metavariables, turns the
universe metavariables of the declaration's type into universe parameters, as
the elaborator does when it adds a declaration, and checks a data goal as an
opaque definition. Proofs with expression metavariables, and proofs with a
universe metavariable that their type does not have, are still rejected.
Outside the kernel check the program is byte for byte version 1; the static
tests check this. `tests/KernelCases.lean` holds the cases, run in the
preflight: version 2 accepts the five valid ones that version 1 rejected and
still rejects the invalid ones.

Following the rules after freezing, the first root is kept unchanged. This
package executes the same frame again under
`artifacts/v65/strict_reexecution_fix1`. The frame and the environment records
are copied byte for byte from the first root; the panels, the strict rule, the
analysis plan, the seeds and the resources are those of the first protocol, and
the freeze refuses otherwise. After the run, `compare_fix1.py` compares every
row with the first root's row: the only differences allowed are the kernel
fields of branches whose first-root kernel check failed, and what follows from
them. The audit fails if there is any other difference.

## Requirements

- `/home/music/mzz/MZX` with this package unzipped into
  `MZX/experiment65_strict_reexecution_fix1`. The first package
  (`MZX/experiment65_strict_reexecution`) stays where it is.
- The first root `MZX/artifacts/v65/strict_reexecution`, complete, and its 36
  checkouts in `MZX/external_repos/experiment65_strict`. Nothing is rebuilt.
- The two archives of the first package (Exp64 and Exp50 results) in
  `MZX/exports/`, for the reproduction gate.

## Run order

All commands run from `/home/music/mzz/MZX`.

```bash
cd /home/music/mzz/MZX
source ~/mzz/MZX/exp_env.sh
export MZX_ROOT=/home/music/mzz/MZX
export EXP65_ROOT=$MZX_ROOT/artifacts/v65/strict_reexecution_fix1
P=$MZX_ROOT/experiment65_strict_reexecution_fix1

# 0. Static tests (seconds)
python3 $P/tests/test_exp65_static.py

# 1. The fix1 root, copied from the first root (seconds; refuses if it exists)
python3 $P/make_fix1_root.py

# 2. Preflight: unit tests, kernel tests, header check, 16-root pilot (minutes)
python3 $P/preflight_exp65.py --jobs 12

# 3. Freeze (refuses unless step 2 passed; jobs and timeout are the first root's)
python3 $P/freeze_exp65.py

# 4. Formal run in the background (about 30 minutes with 12 jobs)
bash $P/run_exp65_server_safe.sh

# 5. After the run: reproduction gate, analysis, comparison with the first root, audit, export
python3 $P/compare_exp65_reference.py
python3 $P/analyze_exp65.py
python3 $P/compare_fix1.py
python3 $P/audit_exp65.py --artifact-root $EXP65_ROOT
python3 $P/export_exp65.py
```

Step 2 must report `"preflight_passed": true`, with `kernel_tests_passed`
true. Step 5 must report `"reproduction_gate": true`,
`"only_expected_differences": true` and `"audit_passed": true`. If one of them
is false, stop and send the JSON file it names
(`comparison/reference_comparison.json`, `comparison/fix1_comparison.json` or
`audit/audit.json`).

## Monitor

```bash
cd /home/music/mzz/MZX
export EXP65_ROOT=/home/music/mzz/MZX/artifacts/v65/strict_reexecution_fix1
date
pgrep -af '[r]un_exp65.py|[e]xperiment65_worker.py|[l]ake env lean' | head || echo EXP65_PROCESS_NOT_FOUND
cat $EXP65_ROOT/execution/progress.json 2>/dev/null || echo PROGRESS_NOT_CREATED
tail -n 20 $EXP65_ROOT/logs/run.log 2>/dev/null
free -g; df -h $EXP65_ROOT
```

## Rules after freezing

- One attempt per root. A claim is written before a root starts; a claim
  without a row at restart is recorded as interrupted and not retried.
- A root whose Lean process was killed by a signal (for example by the
  out-of-memory killer) produced no outcome and is executed once more after
  the parallel pass with no other root running. The first row is kept under
  `execution/attempt1`. Timeouts and every other outcome are final.
- If a defect in the execution or recording code is found after freezing, the
  existing artifact root is kept unchanged. The fixed package is frozen again
  under a new root, for example `EXP65_ROOT=$MZX_ROOT/artifacts/v65/strict_reexecution_fix1`.
  Roots, panels and the strict rule do not change.

## What to send back

`MZX/exports/experiment65_strict_reexecution_fix1_results.zip` and its
`.sha256` file. The export of the first root is not touched. The fix1 export is
also the start arm of the Exp66 fix1 run and part of the comparison of Exp67,
so keep it in `MZX/exports/`.
