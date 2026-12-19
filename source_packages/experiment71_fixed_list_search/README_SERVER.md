# Experiment 71: the fixed-list search of Exp70, with the near copies removed and the both key throughout

Exp70 pruned duplicate children in real LeanDojo search with three keys. The
review of the manuscript found that this search differed from the model of
the paper in three ways, and that it could hardly have shown a lost proof.

- The generic tactics held three near copies: `ring_nf` next to `ring`, the
  Aesop configuration with `maxRuleApplications := 16` next to the one with 32,
  and `constructor <;> try assumption` next to `constructor`. Most of the
  saving came from them.
- The next authored step was recognized by the text key of a node, so a node
  with the same text and another structure also got it at rank four.
- A child whose text key equalled that of an ancestor was rejected in every
  policy, so even full expansion merged states by text.
- Few children removed by text differed in structure from the child kept.

Exp71 repeats the search on the same roots, in the same environment and with
the same REPL, and changes exactly these points.

| | Exp70 | Exp71 |
|---|---|---|
| generic tactics | 24 | 21 (the three near copies removed, unless one is an authored step of the root) |
| next authored step recognized by | text key | both key (from a new replay of the authored proof) |
| child rejected when equal to an ancestor in | text key | both key |
| policies | 6 | 7 (adds `sibling_text_divergent`) |
| after a tactic timeout | the same LeanDojo session goes on | a fresh session; the path is replayed |

## Roots

The 4 pilot and 93 formal roots of Exp68 and Exp70, taken from the Exp68
results archive with their panels, authored proofs and the Exp68 replay of
each authored proof. `requalify_exp71.py` replays every authored proof once
more through the Exp70 REPL. It records the text, structure and both keys of
every state on the authored path. A root is left out, and listed, if its text
keys differ from those Exp68 recorded, if a step fails, or if a state on the
path has no structure key. No search runs during the requalification.

## Search and policies

- Breadth first, depth at most 6, 32 expanded nodes, 768 tactic calls, 240 s
  per policy, 30 s per tactic, as in Exp62, Exp68 and Exp70.
- The panel of a root is fixed; the next authored step is moved to rank four
  when the both key of the node is the both key of an authored state.
- A child whose both key equals that of an ancestor is rejected, in every
  policy.
- After a tactic exceeds its 30 s limit, LeanDojo does not resynchronize. The
  worker therefore closes that session, opens a new one, checks that the
  initial state has the root's keys and replays the path of the node before it
  runs the next tactic. Replayed tactics do not count toward the 768 calls, and
  the time spent reopening and replaying does not count toward the 240 s. Both
  are recorded. After 12 new sessions a search stops
  (`session_restart_limit`). In Exp70, timeouts occurred at 2 of the 93 roots.
- One fresh process per job, one job at a time, no retries.

| policy | duplicates are looked for | key | which member is kept |
|---|---|---|---|
| `full` | nowhere | | every child |
| `sibling_text` | among the children of one node | text | the first |
| `sibling_text_divergent` | among the children of one node | text | the first member whose structure differs from the first member's, if there is one |
| `sibling_both` | among the children of one node | both | the first |
| `sibling_struct` | among the children of one node | struct | the first |
| `global_text` | in the whole search | text | the first |
| `global_both` | in the whole search | both | the first |

`sibling_text_divergent` is the most demanding version of the random choice in
Corollary 1. If equal text were enough for safety, it would solve exactly what
`sibling_text` solves.

## Decision and prespecified reports

The decision is frozen before the formal stage. It is made separately for
`sibling_both` and for `global_both` against `full`, with the four conditions
of Exp62, Exp68 and Exp70 in order. `n` is the number of formal roots that
passed the requalification.

1. **Integrity.** Every job has one receipt and every found proof was
   recompiled.
2. **Information.** `full` solves at least ceil(n × 48/64) roots in two or more
   steps (70 when n = 93).
3. **Coverage.** A loss is a root that `full` solves and the policy does not.
   An incomplete pair counts as a loss, and so does a root whose control does
   not recompile. The one-sided 95% Wilson upper bound of the losses must be at
   most 0.05 (at most one loss when n = 93).
4. **Efficiency.** The paired saving of tactic calls must have a positive
   one-sided 95% lower bound, over at least ceil(n × 60/64) roots (88 when
   n = 93).

Reported without a decision, but fixed before the run:
- **Theorem 1.** At every root that `full` solves without a timeout or a
  restart in either search, `sibling_both` and `global_both` solve it with no
  more tactic calls, no more expanded nodes, and the same proof. Every
  exception is listed.
- **The divergent choice.** `sibling_text_divergent` against `sibling_text`,
  root by root, with the number of roots at which the divergent policy kept a
  member other than the first. That number is the effective size of this test.
- **Exposure.** For every text policy, the removed children whose structure
  differs from the child kept. In every policy, the children whose text key
  equals an ancestor's while their both key does not (Exp70 rejected them).
- The other policies against `full`, the both key against the text key, the
  duplicates at the nodes of `full`, the recompilation, the timeouts and
  restarts, and the two sets separately.

## Requirements

Use the server and environment where Exp68 and Exp70 ran. Nothing is
installed or changed globally.

- **Environment.** The conda environment `leandojo_v2_env`, with LeanDojo
  4.20.0. Exp71 itself needs only the Python standard library.
- **mathlib4 checkout.** The traced checkout of Exp62, Exp68 and Exp70, at
  `~/.cache/lean_dojo/leanprover-community-mathlib4-29dcec074de168ac2bf835a77ef68bbe069194c5/mathlib4`.
  Set `EXP71_MATHLIB_REPO` if it is elsewhere. It is only read.
- **The Exp70 REPL build.** Exp71 uses it unchanged, from
  `MZX/artifacts/v70/structure_key_search/repl` (set `EXP71_REPL_ROOT` if it is
  elsewhere). Its `receipt.json` must have SHA-256 `d49df546…`, and every
  built file must still have the SHA-256 that the receipt records. If the
  folder is gone, unzip it from `experiment70_structure_key_search_results.zip`
  (members `artifacts/v70/structure_key_search/repl/`) into `MZX`.
- **MZX folder.** `/home/music/mzz/MZX` must hold
  `exports/experiment68_search_policies_results.zip` (SHA-256 `5377c290…`), or
  the zip directly in `MZX`.
- **Memory for recompilation.** Up to about 5 GB per compile, four in parallel
  by default.
- **No other Lean experiment** should run on the same server during steps 5
  and 8.

## Run order

All commands run from `/home/music/mzz/MZX`.

```bash
cd /home/music/mzz/MZX
unzip -o experiment71_fixed_list_search.zip
conda activate leandojo_v2_env
export MZX_ROOT=/home/music/mzz/MZX
export EXP71_ROOT=$MZX_ROOT/artifacts/v71/fixed_list_search
P=$MZX_ROOT/experiment71_fixed_list_search

# 0. Tests without Lean (under a minute): static checks, then the whole pipeline on a fake LeanDojo
python3 $P/tests/test_exp71_static.py
python3 $P/tests/fake_pipeline/harness.py

# 1. Roots from the Exp68 archive, near copies removed (seconds); no Lean
python3 $P/build_exp71_frame.py

# 2. Static tests again: they now also check the frame against the recorded SHA-256
python3 $P/tests/test_exp71_static.py

# 3. Replay the authored proofs through the Exp70 REPL (LeanDojo, about 10 to 20 minutes); no search
python3 $P/requalify_exp71.py --stage pilot
python3 $P/requalify_exp71.py --stage formal

# 4. Freeze the pilot
python3 $P/freeze_exp71.py --stage pilot

# 5. Pilot search and recompilation in the background (about 30 minutes)
bash $P/run_exp71_server_safe.sh pilot
tail -3 $EXP71_ROOT/logs/pilot.log         # repeat until EXP71-pilot-DONE

# 6. Pilot analysis and audit
python3 $P/analyze_exp71.py --stage pilot
python3 $P/audit_exp71.py --stage pilot
```

**Stop after step 6.** Send the output of steps 2, 3, 4 and 6. The formal
freeze refuses unless the pilot passed its gate: every pilot root
requalified, no failed job, every pilot control recompiles, and every state
got a structure key.

```bash
# 7. Freeze the formal stage (never overwrites)
python3 $P/freeze_exp71.py --stage formal

# 8. Formal search (651 jobs, about 7 to 9 hours), then recompilation (1 to 3 hours)
bash $P/run_exp71_server_safe.sh formal 4

# 9. After EXP71-formal-DONE: analysis, independent audit, export
python3 $P/analyze_exp71.py --stage formal
python3 $P/audit_exp71.py --stage formal
python3 $P/export_exp71.py
```

## Monitor

```bash
tail -3 $EXP71_ROOT/logs/formal.log
python3 -c "import json; d=json.load(open('$EXP71_ROOT/formal/execution/progress.json')); print(d['completed_jobs'], '/', d['planned_jobs'], 'failures', d['operational_failures'])"
ls $EXP71_ROOT/formal/recompile/units 2>/dev/null | wc -l
```

## Resuming

- **Requalification.** Can be started again; finished roots are kept. A root
  whose attempt failed operationally (the session did not open, the worker
  died) is tried once more; a root whose replay differs from Exp68 is not.
- **Search.** `run_exp71_server_safe.sh` can be started again; it continues
  with the next job. The job that was running when the process stopped is not
  rerun; it gets a failure receipt and counts as incomplete.
- **Recompilation.** Can be started again; compiles with a receipt are kept.
- **Steps 1, 3 (summary), 4 and 7** refuse to overwrite what they wrote.
- **After a freeze,** the package files and the Exp70 REPL files must not
  change. The runner, the analysis and the audit check both.

## Outputs

`$EXP71_ROOT` holds:
- `frame/`: the roots with the reduced panels, and `receipt.json`;
- `requalification/pilot/` and `requalification/formal/`: one receipt per
  attempt, the requalified targets and `summary.json` (roots left out and why);
- `pilot/` and `formal/`: `frozen/` (design, targets, jobs), `execution/` (one
  receipt per job, with every executed tactic, its session and the three keys
  of its result, and the restarts), `recompile/`, `analysis/` and `audit/`;
- `logs/`.

The export is `MZX/exports/experiment71_fixed_list_search_results.zip` with
its `.sha256`.

## What the audit checks

`audit_exp71.py` does not use the analysis code or the selection code.
- Every frozen root is an Exp68 root whose panel is the Exp68 panel minus the
  near copies (by the audit's own rule), and whose both-key map is the one its
  requalification receipt gives; the text keys of the replay are those of Exp68.
- Every search is replayed from its executed tactics alone, with the audit's own
  statement of each policy (including the divergent choice), the authored step
  placed by the both key and ancestors compared by the both key. A tactic after
  a timeout must run in a new session, and a new session may start only after a
  timeout.
- The losses, savings, comparisons, the Theorem 1 check and the duplicate
  statistics are recounted, and every recompiled file is checked against its
  source and its stored Lean output.
