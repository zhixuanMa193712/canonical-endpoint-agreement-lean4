# Experiment 69 (fix1): one more step from states that a key merges

**Correction fix1.** The first pilot, in `artifacts/v69/key_continuation`, did not pass its gate.
Two of 5,434 continuations gave a different outcome when the members and the continuations ran
in the reverse order. The worker had restored only part of the saved state between
continuations: Lean's `saveState` keeps the name generator and the caches. Version 2 of the
worker restores the whole state before every continuation. Nothing else changes.
- The first root is kept as it is.
- This package works in `artifacts/v69/key_continuation_fix1`.
- Its frame must be byte for byte the frame of the first root, and `build_exp69_frame.py`
  checks this.
- The replay, the generation and the pilot run again under the new root.

The pruning argument of the manuscript needs a state key that respects tactic execution. Two
states with the same key should behave the same under one more tactic: it succeeds on both or
fails on both, and when it succeeds the two results again have the same key. Exp69 tests this
for the textual and the structural key on pairs of real states that one of the keys merges.

## Design

**Pairs.** The pairs come from the exported results of Exp65 fix1, Exp66 fix1 and Exp67.
- At every root, the members are the branches that succeed strictly, leave goals and change the
  state. These are the 23 programs and the candidates of the two models.
- Two members form a pair when their endpoints agree under one key or both.
- Pairs that agree under the textual key only (929) and under the structural key only (37,191)
  are all kept.
- Of the 12,137 pairs that agree under both keys, a seeded sample of 2,000 is kept.
- Together these give 772 roots and 9,608 members.
- The pilot uses the 20 Exp67 pilot roots, which are in no sample: 10 roots, 80 members and
  116 pairs.

**Continuations.** From the state of each member, the same tactics are executed on both members
of a pair.
1. The 23 programs.
2. 16 samples of BFS-Prover-V2, drawn at the state of the first member of the pair's group
   under that key (the anchor), with the sampling settings of Exp67.
3. `exact n`, `clear n` and `revert n` for every accessible hypothesis name `n` in the group.

A continuation runs on all remaining goals, as the next tactic of a proof would, from the same
saved state each time. It is judged by the strict rule of Exp65, applied to the proof of the
root.

**Violation.** A pair violates a key when one of these holds.
- Some continuation succeeds on one member only.
- Some continuation succeeds on both, but the two results differ under that key.

The measure is the share of pairs with a violation, for each key, class of pair and group of
continuations, with 95% Wilson intervals. The key that the manuscript proposes (the structural
record plus the names of accessible hypotheses, with instance arguments replaced by their
class) is computed for the same states and analysed as a prespecified secondary key.

**Confirmation.** After the formal run, some violations are executed again in isolation: the
member, then that continuation alone, in a fresh state. These are up to 40 per key, class and
group, plus the shortest of every key, kind and group. The shortest confirmed ones are the
counterexamples for the theory section.

**Lean program.** `Experiment69ContinuationWorker.lean` is the Exp65 measurement program,
version 2, unchanged, with a `continue` mode appended. The static test checks the unchanged
part.

## Requirements

Use the server of Exp65 to Exp67 (10.20.115.206).
- **Results.** `MZX/exports/` must hold `experiment65_strict_reexecution_fix1_results.zip`,
  `experiment66_intermediate_roots_fix1_results.zip` and
  `experiment67_model_candidates_results.zip`. They are checked by SHA-256.
- **Checkouts.** The 36 checkouts of Exp65 are needed, at the paths recorded in the Exp67
  export. Each source file is checked by SHA-256 before it runs.
- **Generation.** The GPU, the environment `MZX/exp67_env` and the model
  `MZX/models/bfs_prover_v2_7b` are needed for this step only.
- **Lean.** `lean` must be on the PATH through elan, with the 4.27.0 toolchain installed (as
  for Exp65).
- **Memory.** Each Lean process takes up to about 6 GB; 12 parallel processes is the default.
- **No other Lean experiment** should run at the same time.

## Run order

All commands run from `/home/music/mzz/MZX`.

```bash
cd /home/music/mzz/MZX
unzip -o experiment69_key_continuation_fix1.zip
source ~/mzz/MZX/exp_env.sh
export MZX_ROOT=/home/music/mzz/MZX
export EXP69_ROOT=$MZX_ROOT/artifacts/v69/key_continuation_fix1
P=$MZX_ROOT/experiment69_key_continuation_fix1
V=$MZX_ROOT/exp67_env/bin/python

# 0. Tests: static (seconds), then the whole pipeline with real Lean on tests/ContinuationCases.lean (minutes)
python3 $P/tests/test_exp69_static.py
python3 $P/tests/pipeline_test.py

# 1. The frame (about a minute; nothing runs)
python3 $P/build_exp69_frame.py

# 2. Pilot: replay of the members (CPU, background) and generation at the anchors (GPU)
bash $P/run_exp69_server_safe.sh replay pilot 12
$V $P/generate_exp69.py --stage pilot
tail -3 $EXP69_ROOT/logs/replay-pilot.out          # repeat until EXP69-replay-pilot-DONE

# 3. Pilot: freeze (runs the Lean test cases), run forward and in reverse order, gate, audit
python3 $P/freeze_exp69.py --stage pilot
bash $P/run_exp69_server_safe.sh run pilot 12
tail -3 $EXP69_ROOT/logs/run-pilot.out             # repeat until EXP69-run-pilot-DONE
python3 $P/analyze_exp69.py --stage pilot
python3 $P/audit_exp69.py --stage pilot
```

**Stop after step 3.** Send the outputs of steps 1 to 3. The pilot gate requires all of these.
- Every pilot job is complete.
- The forward and the reverse run agree on every member and continuation.
- The Lean test cases matched at the freeze.

The freeze prints how many continuations the stage has; the pilot's run time gives the
estimate for the formal stage.

```bash
# 4. Formal: replay (CPU) and generation (GPU) can run at the same time
bash $P/run_exp69_server_safe.sh replay formal 12
nohup $V $P/generate_exp69.py --stage formal > $EXP69_ROOT/logs/generate-formal.out 2>&1 &
tail -3 $EXP69_ROOT/logs/replay-formal.out; tail -2 $EXP69_ROOT/logs/generate-formal.out

# 5. After both finish: freeze and run the formal stage (many hours)
python3 $P/freeze_exp69.py --stage formal
bash $P/run_exp69_server_safe.sh run formal 12

# 6. After EXP69-run-formal-DONE: confirmation (background), then analysis, audit, export
bash $P/run_exp69_server_safe.sh confirm formal 12
python3 $P/analyze_exp69.py --stage formal
python3 $P/audit_exp69.py --stage formal
python3 $P/export_exp69.py
```

## Monitor

```bash
tail -3 $EXP69_ROOT/logs/run-formal.out
ls $EXP69_ROOT/execution/formal/rows | wc -l; wc -l < $EXP69_ROOT/frozen/formal/jobs.jsonl
free -g; nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv
```

## Rules

- **Claims.** A job writes a claim before it starts. A claim without a row at a restart is
  recorded as interrupted, and that job is not run again.
- **Killed processes.** A Lean process killed by a signal is run once more, alone, after the
  parallel pass. Timeouts and every other outcome are final.
- **Partial rows.** A process that times out keeps the members it finished. A pair whose rows
  are incomplete is not compared, and it is listed.
- **Resuming.** Every step can be started again and resumes. The frame, the freezes and the
  export never overwrite.
- **Fixes after a freeze.** If a defect in the execution or recording code is found, the frozen
  root is kept. The fix is frozen again under a new root with the next fix suffix.

## What to send back

`MZX/exports/experiment69_key_continuation_fix1_results.zip` and its `.sha256`.
