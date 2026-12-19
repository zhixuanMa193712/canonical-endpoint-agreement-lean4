# Experiment 70: duplicate pruning with a structure key in real LeanDojo search

Exp68 removed duplicate children by the printed text of the state, because
LeanDojo returns only that text. Exp69 then showed that states with the same
text can behave differently, and that states equal in text and in structure
did not. So the search of Exp68 used a comparison that the safety test found
unsafe, and the comparison that the test supports was never run in search.

Exp70 closes this gap. It repeats the search of Exp68 on the same 93 theorems,
in the same environment, with a REPL that returns a structure key next to the
printed text. Duplicates are then removed by three keys.

- **text.** The text key of Exp62 and Exp68, unchanged.
- **struct.** The structure key. It is a hash of the structural record used in
  Exp65 to Exp69: the goals in order, every hypothesis with its type and value,
  the target, and the kind of each goal. It ignores hypothesis names and case
  tags.
- **both.** Equal text and equal structure.

## Roots

The roots are those of Exp68, copied byte for byte from its results archive:
the 4 pilot roots and the 93 formal roots, with their candidate panels and
authored proofs. Nothing is requalified. The search refuses a root whose live
initial state does not have the text key recorded for it.

| set | depth 2 | depth 3 to 6 |
|---|---|---|
| `exp62_confirmation` | 32 | 32 |
| `exp62_unused_qualified` | 6 | 23 |

## Search and policies

The search is that of Exp62 and Exp68, unchanged.
- Breadth first, depth at most 6, 32 expanded nodes, 768 tactic calls, 240 s
  per policy, 30 s per tactic.
- The candidate panel is fixed per root, with the next authored step at rank
  four. The step is recognized by the text key of the node, in every policy.
- A child whose text key equals that of an ancestor is rejected, in every
  policy.
- One fresh process and one fresh LeanDojo session per job, one job at a time,
  no retries.

Six policies run at every root, in a cyclic order fixed per root.

| policy | duplicates are looked for | key | in Exp68 |
|---|---|---|---|
| `full` | nowhere | | `full` |
| `sibling_text` | among the children of one node | text | `effect_aware` |
| `sibling_both` | among the children of one node | both | |
| `sibling_struct` | among the children of one node | struct | |
| `global_text` | in the whole search | text | `global_merge` |
| `global_both` | in the whole search | both | |

A state whose structure key could not be computed gets a key of its own. It is
then never removed under the struct or the both key, and it is counted.

## The REPL

LeanDojo talks to Lean through the file `Lean4Repl.lean` in the traced
checkout. Exp70 does not change that file, the checkout, or LeanDojo.

- `build_exp70_repl.py` reads `Lean4Repl.lean` and derives `Exp70Repl.lean`
  from it by fixed text replacements (`experiment70_repl_patch.py`). The copy
  has its own namespace and tactic name, and its answers carry three more
  fields. The lines that run a tactic and print the state are the original
  ones. If the file of the checkout does not have the expected lines, the build
  refuses.
- `lean/Exp70Structure.lean` computes the structure key. It only reads the
  state. It runs in Lean's interpreter, so it has two limits: an expression
  nested more than 1,000 deep, or a state with more than 200,000 expression
  nodes to visit, gets no key and is reported with an error instead.
- Both files are compiled with the Lean of the checkout into
  `$EXP70_ROOT/repl/lib`. The searches find them through `LEAN_PATH`, which is
  set only inside the worker processes.
- The build then runs three self-tests on core Lean. The first compares the
  key with the reference encoder of Exp65 to Exp69 on 35 states. The second
  sends the same 18 requests to LeanDojo's REPL and to the Exp70 REPL and
  requires the same answers. The third builds states just inside and far
  beyond the two limits and requires a key inside, an error beyond, and a
  REPL that goes on working.
- In Python, a subclass of LeanDojo's `Dojo` replaces the tactic name in the
  modified theorem file and keeps the last line the REPL answered.

## Decision

The decision is frozen before the formal stage. It is made separately for
`sibling_both` and for `global_both` against `full`, with the four conditions
of Exp62 and Exp68 in order.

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

A root counts as solved only if the found proof recompiles in its source file
with no error, no `sorry` and no `sorryAx`. The same decision is also computed
with search-level solves.

The following are reported descriptively.
- `sibling_text`, `global_text` and `sibling_struct` against `full`.
- The both key against the text key, root by root: solved, tactic calls,
  expanded nodes, and how many children the text key removed although their
  structure differed from the child that was kept.
- The duplicates under each key at the nodes of `full`, which runs every child.
- The agreement of `full`, `sibling_text` and `global_text` with the archived
  Exp68 receipts: solved, proof, calls, nodes, stop reason, every executed
  tactic with its result and text key. A comparison is marked when either run
  had a timeout. Where everything agrees, the time spent in the tactics is
  compared with Exp68, which shows what the structure key costs.
- Losses and savings without the roots where any policy had a timeout.
  LeanDojo does not resynchronize after a tactic exceeds its 30 s limit, so
  later answers of that search may belong to earlier tactics. Exp70 leaves
  this as it was in Exp62 and Exp68. In Exp68 it concerned 2 of the 93 roots.
- The two sets separately.

## Requirements

Use the server and environment where Exp68 ran. Nothing is installed or
changed globally.

- **Environment.** The conda environment `leandojo_v2_env`, with LeanDojo
  4.20.0. Exp70 itself needs only the Python standard library.
- **mathlib4 checkout.** The traced checkout that Exp62 and Exp68 used, at
  `~/.cache/lean_dojo/leanprover-community-mathlib4-29dcec074de168ac2bf835a77ef68bbe069194c5/mathlib4`.
  Set `EXP70_MATHLIB_REPO` if it is elsewhere. In that folder,
  `lake env lean --version` must report Lean 4.10.0-rc1; the build and the
  freeze check this. The checkout is only read.
- **MZX folder.** `/home/music/mzz/MZX` must hold
  `exports/experiment68_search_policies_results.zip` (SHA-256 `5377c290…`).
  The zip may also be directly in `MZX`.
- **Memory for recompilation.** Each compile loads the imports of one mathlib
  file, up to about 5 GB. Four compiles run in parallel by default; check
  `free -g`.
- **No other Lean experiment** should run on the same server during steps 5
  and 8.

## Run order

All commands run from `/home/music/mzz/MZX`.

```bash
cd /home/music/mzz/MZX
unzip -o experiment70_structure_key_search.zip
conda activate leandojo_v2_env
export MZX_ROOT=/home/music/mzz/MZX
export EXP70_ROOT=$MZX_ROOT/artifacts/v70/structure_key_search
P=$MZX_ROOT/experiment70_structure_key_search

# 0. Tests without Lean (under a minute): static checks, then the whole pipeline on a fake LeanDojo
python3 $P/tests/test_exp70_static.py
python3 $P/tests/fake_pipeline/harness.py

# 1. Build the REPL and run its three self-tests (Lean, a few minutes)
python3 $P/build_exp70_repl.py

# 2. Roots from the Exp68 archive (seconds); no Lean
python3 $P/build_exp70_frame.py

# 3. Static tests again: they now also check the frame
python3 $P/tests/test_exp70_static.py

# 4. Freeze the pilot
python3 $P/freeze_exp70.py --stage pilot

# 5. Pilot search and recompilation in the background (about 20 minutes)
bash $P/run_exp70_server_safe.sh pilot
tail -3 $EXP70_ROOT/logs/pilot.log         # repeat until EXP70-pilot-DONE

# 6. Pilot analysis
python3 $P/analyze_exp70.py --stage pilot
```

**Stop after step 6.** Send the output of steps 1, 4 and 6. The formal freeze
refuses unless the pilot passed its gate:
- no failed job;
- the control of every pilot root recompiles;
- every state got a structure key;
- `full`, `sibling_text` and `global_text` agree with the Exp68 pilot receipts
  in every field, for every comparison without a timeout.

If step 1 fails, send what it printed. It names the file with the details.
Nothing has to be cleaned up before a new attempt.

```bash
# 7. Freeze the formal stage (never overwrites)
python3 $P/freeze_exp70.py --stage formal

# 8. Formal search (558 jobs, about 6 to 8 hours), then recompilation (1 to 3 hours)
bash $P/run_exp70_server_safe.sh formal 4

# 9. After EXP70-formal-DONE: analysis, independent audit, export
python3 $P/analyze_exp70.py --stage formal
python3 $P/audit_exp70.py --stage formal
python3 $P/export_exp70.py
```

## Monitor

```bash
tail -3 $EXP70_ROOT/logs/formal.log
python3 -c "import json; d=json.load(open('$EXP70_ROOT/formal/execution/progress.json')); print(d['completed_jobs'], '/', d['planned_jobs'], 'failures', d['operational_failures'])"
ls $EXP70_ROOT/formal/recompile/units 2>/dev/null | wc -l
```

## Resuming

- **Search.** `run_exp70_server_safe.sh` can be started again; it continues
  with the next job. The job that was running when the process stopped is not
  rerun. It gets a failure receipt and counts as incomplete, as in Exp62 and
  Exp68.
- **Recompilation.** It can be started again (the same script, or
  `python3 $P/recompile_exp70.py --stage formal --jobs 4`). Compiles with a
  receipt are kept, and an interrupted compile is redone. The search is not
  affected.
- **Steps 1, 2, 4 and 7** refuse to overwrite what they already wrote. Step 1
  run again only verifies the build.
- **After a freeze,** the built REPL files and the package files must not
  change. The runner and the analysis check both.

## Outputs

`$EXP70_ROOT` holds the following.
- `repl/`: the two Lean sources, the compiled modules, the self-test files and
  `receipt.json`.
- `frame/`: the roots copied from Exp68 and `receipt.json`.
- `pilot/` and `formal/`:
  - `frozen/`: the design, targets and jobs;
  - `execution/`: one receipt per job, with every executed tactic and the
    three keys of its result;
  - `recompile/`: the written files, Lean's output and one receipt per
    compile;
  - `analysis/`: `summary.json`, the per-root table, the key comparison table,
    the recompile failures and the reproduction table;
  - `audit/`.

The export is
`MZX/exports/experiment70_structure_key_search_results.zip` with its `.sha256`.

## What the audit checks

`audit_exp70.py` does not use the analysis code or the selection code. It
replays every search from its executed tactics alone. It rebuilds the queue
with its own statement of the policy and requires, at every expanded node,
the recorded parent, the order of the candidates and the three keys to be
what the replay expects. It also recounts the losses, the savings, the key
comparison, the duplicates and the agreement with Exp68, and it checks every
recompiled file against its source and its stored Lean output.
