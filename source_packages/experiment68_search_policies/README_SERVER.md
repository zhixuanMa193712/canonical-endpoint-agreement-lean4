# Experiment 68: search policies in real LeanDojo proof search

Exp62 showed that pruning branches by the endpoint key loses no solves at 64
roots while saving tactic calls. Exp68 repeats that search in the same
environment and adds three things.

- **global_merge, run live.** A branch is kept only the first time its endpoint
  key appears anywhere in the search. Exp62 only replayed this offline.
- **random_representative.** Among the children of one node that share a key,
  a random member is kept instead of the first, in the place of the first. If
  the key stands for the state, this changes nothing.
- **Recompilation.** Every proof a search finds is written back into its
  source file and compiled with Lean, followed by `#print axioms`. A root
  counts as solved only if that compile has no error, no `sorry`, and no
  `sorryAx`. The authored proof of every root is written back the same way, as
  the control.

## Roots

| set | depth 2 | depth 3 to 6 |
|---|---|---|
| `exp62_confirmation` (the 64 Exp62 roots) | 32 | 32 |
| `exp62_unused_qualified` (passed Exp62 qualification, not used) | 6 | 23 |

The pilot uses the first two Exp62 pilot roots of each depth, which are in
neither set. Before anything else, every root is replayed as in the Exp62
qualification. A root whose replay differs from its Exp62 receipt is excluded
and listed, and it is not replaced.

## Search and policies

The search is that of Exp62, unchanged.
- Breadth first, depth at most 6, 32 expanded nodes, 768 tactic calls, 240 s
  per policy, 30 s per tactic.
- The candidate panel is fixed per root, with the next authored step at rank
  four.
- One fresh process and one fresh LeanDojo session per job, one job at a time,
  no retries.

Six policies run at every root, in a cyclic order fixed per root: `full`,
`effect_aware`, `global_merge`, `random_representative`, `head_dedup` and
`fixed_budget_random`. The last two are descriptive.

## Decision

The decision is frozen before the formal stage. It is made separately for
`effect_aware` and for `global_merge` against `full`, with four conditions in
the order of Exp62.

1. **Integrity.** Every job has one receipt and every found proof was
   recompiled.
2. **Information.** `full` solves at least 48/64 of the roots in two or more
   steps.
3. **Coverage.** A loss is a root that `full` solves and the policy does not.
   An incomplete pair counts as a loss, and so does a root whose control does
   not recompile. The one-sided 95% Wilson upper bound of the losses must be at
   most 0.05.
4. **Efficiency.** The paired saving of tactic calls must have a positive
   one-sided 95% lower bound, over at least 60/64 of the roots.

The same decision is also computed with search-level solves (no
recompilation), as Exp62 counted them.

The following are reported descriptively:
- `random_representative` against `effect_aware`, with every differing root
  listed;
- the recompilation rate of each policy;
- the agreement with the archived Exp62 receipts (solved, proof, calls,
  nodes, stop reason, every executed tactic with its result);
- the two sets separately.

## Requirements

Use the server and environment where Exp62 ran. Nothing is installed or
changed globally.

- **Environment.** The conda environment `leandojo_v2_env`, with LeanDojo
  4.20.0. Exp68 itself needs only the Python standard library.
- **mathlib4 checkout.** The traced checkout that Exp62 used, at
  `~/.cache/lean_dojo/leanprover-community-mathlib4-29dcec074de168ac2bf835a77ef68bbe069194c5/mathlib4`.
  Set `EXP68_MATHLIB_REPO` if it is elsewhere. In that folder,
  `lake env lean --version` must report Lean 4.10.0-rc1, and the freeze checks
  this. The checkout is only read, never changed.
- **MZX folder.** `/home/music/mzz/MZX` must hold
  `leandojo_benchmark_4/random/test.json` and
  `exports/experiment62_multistep_solvable_search_fix1_results.zip` (SHA-256
  `b2960650…`). The zip may also be directly in `MZX`.
- **Memory for recompilation.** Each compile loads the imports of one mathlib
  file, up to about 5 GB. Four compiles run in parallel by default; check
  `free -g`.
- **No other Lean experiment** should run on the same server during steps 3,
  6 and 9.

## Run order

All commands run from `/home/music/mzz/MZX`.

```bash
cd /home/music/mzz/MZX
unzip -o experiment68_search_policies.zip
conda activate leandojo_v2_env
export MZX_ROOT=/home/music/mzz/MZX
export EXP68_ROOT=$MZX_ROOT/artifacts/v68/search_policies
P=$MZX_ROOT/experiment68_search_policies

# 0. Tests without Lean (seconds): static checks, then the whole pipeline on a fake LeanDojo
python3 $P/tests/test_exp68_static.py
python3 $P/tests/fake_pipeline/harness.py

# 1. Roots from the Exp62 archive (seconds); no Lean
python3 $P/build_exp68_targets.py

# 2. Static tests again: they now also check the frame against the offline build
python3 $P/tests/test_exp68_static.py

# 3. Requalification of the 97 roots (Lean, about 15 to 30 minutes)
nohup python3 $P/requalify_exp68.py --workers 2 > $EXP68_ROOT/requalify.out 2>&1 &
tail -3 $EXP68_ROOT/requalify.out          # repeat; it ends with a JSON summary

# 4. Freeze the pilot
python3 $P/freeze_exp68.py --stage pilot

# 5. Pilot search and recompilation in the background (minutes)
bash $P/run_exp68_server_safe.sh pilot
tail -3 $EXP68_ROOT/logs/pilot.log         # repeat until EXP68-pilot-DONE

# 6. Pilot analysis
python3 $P/analyze_exp68.py --stage pilot
```

**Stop after step 6.** Send the last lines of `requalify.out` and the output
of steps 4 and 6. The formal freeze refuses unless the pilot passed its gate:
no failed job, and the control of every pilot root recompiles.

```bash
# 7. Freeze the formal stage (never overwrites)
python3 $P/freeze_exp68.py --stage formal

# 8. Formal search (558 jobs, about 4 to 5 hours), then recompilation (1 to 3 hours)
bash $P/run_exp68_server_safe.sh formal 4

# 9. After EXP68-formal-DONE: analysis, independent audit, export
python3 $P/analyze_exp68.py --stage formal
python3 $P/audit_exp68.py --stage formal
python3 $P/export_exp68.py
```

## Monitor

```bash
tail -3 $EXP68_ROOT/logs/formal.log
python3 -c "import json; d=json.load(open('$EXP68_ROOT/formal/execution/progress.json')); print(d['completed_jobs'], '/', d['planned_jobs'], 'failures', d['operational_failures'])"
ls $EXP68_ROOT/formal/recompile/units 2>/dev/null | wc -l
```

## Resuming

- **Search.** `run_exp68_server_safe.sh` can be started again; it continues
  with the next job. The job that was running when the process stopped is not
  rerun. It gets a failure receipt and counts as incomplete, as in Exp62.
- **Recompilation.** It can be started again (the same script, or
  `python3 $P/recompile_exp68.py --stage formal --jobs 4`). Compiles with a
  receipt are kept, and an interrupted compile is redone. The search is not
  affected.
- **Steps 1, 4 and 7** refuse to overwrite what they already wrote.

## Outputs

`$EXP68_ROOT` holds the following.
- `frame/`: the roots and the copied Exp62 qualification receipts.
- `requalification/`: the replay receipts and `summary.json`, with the
  eligible and the excluded roots.
- `pilot/` and `formal/`:
  - `frozen/`: the design, targets and jobs;
  - `execution/`: one receipt per job, with every executed tactic;
  - `recompile/`: the written files, Lean's output and one receipt per
    compile;
  - `analysis/`: `summary.json`, the per-root table, the
    random-representative table, the recompile failures and the reproduction
    table;
  - `audit/`.

The export is
`MZX/exports/experiment68_search_policies_results.zip` with its `.sha256`.
