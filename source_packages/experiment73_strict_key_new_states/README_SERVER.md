# Experiment 73: the strict comparison tested on new states

Exp69 found that neither printed text nor the structural record alone is safe, and the paper
proposes to require both. All failures of that combination in Exp69 were differences in the
numbering of internal names, which the text normalization of the paper does not remove. That
classification, and the one of idle steps, was made after the data were seen. Exp73 fixes the
normalization and tests the combination prospectively on states no earlier experiment used.

## Design

**Corrected text key.** Internal names (`?m.N`, `?u.N`, `_uniq.N`, `_fvar.N`, `_let_match.N`,
`_match.N`, `_auxLemma.N`, `_proof_N` and the superscripts after `✝`) are renumbered in order of
first occurrence, one sequence per kind. They are no longer merged into one token, so their
pattern is kept. White space is handled as before.

**Strict comparison.** Two states are equal when their corrected texts and their structural
records are both equal.

**New states.**
- Theorem starts: in each of the 32 strict-frame repositories, the theorems of the Exp63
  screening frame that Exp65, Exp66 and Exp67 did not use, in the hash order of Exp63. The first
  16 that qualify are taken. Six repositories have fewer unused theorems, and one has none.
- Middle steps: for each of these theorems, one step from the middle of its proof, from the
  frozen Exp66 pool and by its rules (at most 3 tried, in the Exp66 order).
- A root qualifies when, in a fresh Lean process, its authored step succeeds under the strict
  rule and reaches the recorded state under the strict comparison.
- Expected: about 450 theorem starts and 250 to 300 middle steps.
- The pilot uses the first 2 qualified theorems of the 8 repositories with the most unused
  theorems, with their middle steps (about 28 roots). These are not formal roots.

**Candidates at each state.** The 23 programs of Exp65, then the distinct samples among 64 of
BFS-Prover-V2 (the settings and model files of Exp67). They are executed with the Exp69
worker, under the strict rule of Exp65.

**Pairs.** Members are candidates that succeed, leave goals and change the state. Per state,
at most 8 pairs equal under the strict comparison are kept, and at most 4 each of pairs equal in
corrected text only or in structure only (for the comparison with Exp69). The choice uses a
fixed seed.

**Next tactics.** As in Exp69: the 23 programs, 16 samples of BFS-Prover-V2 at the anchor
state of the pair's group, and `exact n`, `clear n` and `revert n` for every accessible
hypothesis name of the group.

**Failure.** A next tactic succeeds on one state only, or succeeds on both with results that
the comparison distinguishes. An idle step is a failure in which the tactic succeeds on one
state only and leaves it equal to where it started (Definition 2). Idle steps are counted
separately, as fixed here before the data.

## Decision

Frozen before the formal stage.
1. **Unit.** A state with at least one compared strict pair.
2. **Failing state.** One of its strict pairs has a failure under the strict comparison that
   is not an idle step.
3. **Information.** At least 300 such states; otherwise the result is reported without a
   decision.
4. **Pass.** The one-sided 95% upper Wilson bound of the share of failing states is at most 1%.

Reported without a decision:
- the pair-level share, with repositories and states weighted equally and a two-level bootstrap;
- the states and repositories behind the failures;
- every class and comparison as in Exp69, by the sources of the pair and the group of next
  tactics, with and without idle steps;
- the strict pairs under the old text key, which shows the failures that numbering alone causes;
- a confirmation of up to 40 failures per cell, each executed again in isolation.

## Follow-ups

- **twostep.** 300 strict pairs, each with one next tactic that succeeded on both states with
  equal results and left goals. Both results get the programs and the name probes again.
- **push1.** Pairs of Exp69 whose failures under the text key were idle steps or numbering
  differences, 300 of them, one such tactic each. The two states after that tactic get the
  programs and the name probes.
- **push2.** For each push1 pair, up to 4 tactics that agreed at push1 get one more step.

These answer whether the failures that look harmless after one step part ways later.

## The Lean program

`Experiment69ContinuationWorker.lean` is the Exp69 worker, version 2, byte for byte (SHA-256
`2be565b1…`). A step of several tactics, needed for the follow-ups, runs as one tactic
`((t1\n); (t2\n))`. The pilot freeze runs two sets of cases with real Lean, and both must pass.
- The Exp69 cases (`tests/run_continuation_cases.py`) must give their recorded outcomes.
- The composed-step cases (`tests/run_prefix_cases.py`) must reach the same states as the same
  tactics run one after the other.

In the follow-ups, every composed step must also reach the state recorded for it; an item where
it does not is excluded and counted.

## Requirements

Use the server of Exp65 to Exp69. Nothing is installed or changed globally.
- **Archives in `MZX/exports`**, checked by SHA-256:
  - `experiment63_strict_v427_recruitment_results.zip`
  - `experiment65_strict_reexecution_results.zip`
  - `experiment65_strict_reexecution_fix1_results.zip`
  - `experiment66_intermediate_roots_fix1_results.zip`
  - `experiment69_key_continuation_fix1_results.zip`
- **Checkouts.** The 36 Exp65 checkouts, through the map in
  `MZX/artifacts/v65/strict_reexecution` (or set `EXP65_ROOT`).
- **Generation.** `MZX/exp67_env` and `MZX/models/bfs_prover_v2_7b` (files as in Exp67 and
  Exp69, `995a6f89…`), one GPU. Only the four generation commands use them.
- **Lean.** `lean` through elan with the 4.27.0 toolchain, as for Exp69. About 6 GB per
  parallel Lean process.
- **No other Lean experiment** should run during the Lean steps.

## One chain (recommended)

`run_exp73_chain.sh` runs every step below in order, in the background, and checks the gates in
code. Nothing waits for a person.
- The pilot must pass its gate; otherwise the chain stops before the formal roots.
- The formal stage takes 16 theorems per repository. When the pilot projects fewer than 300
  states with strict pairs, it qualifies up to 24 and takes 24.
- The export runs only when the audit passed.
- Every Lean step gets a second pass when the first leaves jobs open.
- Started again, the chain skips what is done and resumes the rest.

```bash
cd /home/music/mzz/MZX
unzip -o experiment73_strict_key_new_states.zip
source ~/mzz/MZX/exp_env.sh
P=$MZX_ROOT/experiment73_strict_key_new_states
nohup bash $P/run_exp73_chain.sh > $MZX_ROOT/exp73_chain.out 2>&1 &
grep -E "^\[" $MZX_ROOT/exp73_chain.out | tail -5     # repeat; the last line ends in DONE or STOP
```

The settings can be changed with `EXP73_JOBS` (default 12), `EXP73_GENERATOR_PYTHON` (default
`MZX/exp67_env/bin/python`), `EXP73_ROOT` and `EXP65_ROOT`. The chain test
(`tests/fake_pipeline/chain_test.py`) runs the chain on the fake pipeline.

## Run order

The steps one by one, as the chain runs them. All commands run from `/home/music/mzz/MZX`.

```bash
cd /home/music/mzz/MZX
unzip -o experiment73_strict_key_new_states.zip
source ~/mzz/MZX/exp_env.sh
export EXP65_ROOT=$MZX_ROOT/artifacts/v65/strict_reexecution
export EXP73_ROOT=$MZX_ROOT/artifacts/v73/strict_key_new_states
P=$MZX_ROOT/experiment73_strict_key_new_states
V=$MZX_ROOT/exp67_env/bin/python

# 0. Tests without Lean or GPU (about a minute)
python3 $P/tests/test_exp73_static.py
python3 $P/tests/fake_pipeline/harness.py

# 1. Verify the 36 checkouts (seconds); must report 36 of 36
python3 $P/verify_exp73_checkouts.py

# 2. The candidate roots from the archives (a few minutes; reads the 1.3 GB Exp66 pool)
python3 $P/build_exp73_pool.py

# 3. Qualification in the background (one to two hours)
bash $P/run_exp73_server_safe.sh qualify 12 16
tail -3 $EXP73_ROOT/logs/qualify.out               # repeat until EXP73-qualify-DONE

# 4-11. Pilot
python3 $P/freeze_exp73_roots.py --stage pilot
$V $P/generate_exp73.py --stage pilot --what roots       # GPU, minutes
bash $P/run_exp73_server_safe.sh measure pilot 12        # until EXP73-measure-pilot-DONE
python3 $P/build_exp73_pairs.py --stage pilot
$V $P/generate_exp73.py --stage pilot --what anchors     # GPU, minutes
python3 $P/freeze_exp73.py --stage pilot                 # runs the Lean cases (minutes)
bash $P/run_exp73_server_safe.sh run pilot 12            # until EXP73-run-pilot-DONE
python3 $P/analyze_exp73.py --stage pilot
```

**By hand, stop after step 11** and send the output of steps 1 to 11. The pilot gate requires
all of these.
- Every pilot job is complete.
- The forward and the reverse runs agree on every member and next tactic.
- Both sets of Lean cases passed at the freeze.

The pilot also prints `expected_formal`, the number of states with strict pairs that the formal
stage should reach. If that number is below 300, the formal stage can take up to 24 theorems per
repository: run step 3 again with `24` in place of `16`, then step 12 with `--starts 24`. After
step 12 the roots are fixed.

```bash
# 12-17. Formal roots, generation, measurement, pairs, anchors, freeze
python3 $P/freeze_exp73_roots.py --stage formal --starts 16
nohup $V $P/generate_exp73.py --stage formal --what roots > $EXP73_ROOT/logs/generate-roots.out 2>&1 &
bash $P/run_exp73_server_safe.sh measure formal 12       # after the generation; until EXP73-measure-formal-DONE
python3 $P/build_exp73_pairs.py --stage formal
nohup $V $P/generate_exp73.py --stage formal --what anchors > $EXP73_ROOT/logs/generate-anchors.out 2>&1 &
python3 $P/freeze_exp73.py --stage formal                # after the anchors

# 18-20. Run (about a day), confirmation, analysis
bash $P/run_exp73_server_safe.sh run formal 12           # until EXP73-run-formal-DONE
bash $P/run_exp73_server_safe.sh confirm formal 12       # until EXP73-confirm-formal-DONE
python3 $P/analyze_exp73.py --stage formal

# 21. Follow-ups (push1 may also run earlier, whenever Lean is free), then their analysis
bash $P/run_exp73_server_safe.sh followup twostep 12     # until EXP73-followup-twostep-DONE
bash $P/run_exp73_server_safe.sh followup push1 12       # until EXP73-followup-push1-DONE
bash $P/run_exp73_server_safe.sh followup push2 12       # after push1
python3 $P/analyze_exp73.py --followups

# 22. Independent audit and export
python3 $P/audit_exp73.py
python3 $P/export_exp73.py
```

## Monitor

```bash
date; tail -n 3 $EXP73_ROOT/logs/*.out
pgrep -af '[q]ualify_exp73|[m]easure_exp73|[r]un_exp73|[c]onfirm_exp73|[f]ollowup_exp73|[g]enerate_exp73|[l]ake env lean' | cut -c1-150 | head
free -g; nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv; df -h $EXP73_ROOT
```

## Rules

- **Claims.** A job writes a claim before it starts. A claim without a row at a restart is
  recorded as interrupted, and that job is not run again.
- **Killed processes.** A Lean process killed by a signal runs once more, alone, after the
  parallel pass. Timeouts and every other outcome are final.
- **Resuming.** Every step can be started again and resumes. The pool, the roots, the pairs,
  the freezes and the export never overwrite.
- **Fixes after a freeze.** If a defect in the execution or recording code is found, the frozen
  root is kept, and the fix is frozen again under a new root with a `_fix1` suffix.

## What the audit checks

`audit_exp73.py` uses neither the analysis code nor the key and pair functions of the protocol.
- It recomputes the corrected text key and the strict key of every member and next step from
  the stored printed states, with its own normalizer.
- It rebuilds the members and pairs from the measurement rows with its own rule; they must equal
  the frozen pairs.
- It checks that the next tactics of every pair are the programs, the anchor's samples and the
  name probes of its group.
- It recounts the states, the failing states, the bound and the decision from the continuation
  rows.

## What to send back

`MZX/exports/experiment73_strict_key_new_states_results.zip` and its `.sha256`.
