# Experiment 72 (revision 4): duplicate merging in best-first search driven by ReProver

## Correction fix1

The formal searches of revision 4 finished (1,920 of 1,920) and recompiled, but
the formal audit failed on two checks. Both defects are in the audit.
- **Replay.** Five searches stopped because Lean crashed on a tactic. The worker
  records that tactic as `operational_exception` and stops, as designed; the
  audit's replay called it an unexpected result. The pilot had no crash.
- **Policy totals.** Three searches stopped when the fresh session after a
  restart gave another initial key (`session_replay_mismatch`). They keep no
  initial state and cannot be replayed, but the analysis counts their merges
  and cycle rejections from the receipts. The audit's recount left them out, so
  the totals of merges and cycle rejections differed by those searches.

What fix1 changes.
- The replay ends a search at a crashed tactic when that tactic is the last
  transition of its last expansion and the receipt stops with
  `operational_failure_during_tactic`.
- The recount takes the counters of the searches that cannot be replayed from
  their receipts, and the audit lists those searches.
- The analysis adds the two supplementary coverage analyses written into the
  plan on 2026-11-23, at root 187 of 640, before the rest of the formal data were
  seen. They are reported beside the frozen decision, which stands: the frozen
  rule without the roots where every policy failed in the same way before the
  policies could differ, and a loss counted only where none completed and
  solved the root. The audit recounts them.
- The fake pipeline now also has Lean crashes, a timeout followed by other keys
  in the fresh session, and a fix1 run of its own.

What is unchanged. Every file that generated, froze, searched or recompiled
anything is byte for byte the r4 file; `experiment72_fix1.py` checks this
against both frozen designs before anything is read. Only the analysis, the
audit, the export, the tests and this README differ.

The roots. `artifacts/v72/reprover_best_first_r4` is kept and only read.
`make_fix1_root_exp72.py` copies it, except the formal analysis and audit, to
`artifacts/v72/reprover_best_first_r4_fix1` and records every copied file with
its SHA-256 in `fix/fix1_receipt.json`. Nothing is searched or recompiled again.
The analysis refuses a fix1 root whose copied files changed, and the audit also
checks that every copied file still equals its original in the first root.

### Commands for fix1 (gpuserver01)

```bash
cd /home/music/mzz/MZX
unzip -o experiment72_reprover_best_first_r4_fix1.zip
source /home/music/mzz/MZX/exp72_vars.sh
F=$MZX_ROOT/experiment72_reprover_best_first_r4_fix1

python3 $F/tests/test_exp72_static.py | tail -1    # EXP72 FIX1 STATIC TESTS PASSED
python3 $F/tests/fake_pipeline/harness.py | tail -3 # a few minutes; ends with FAKE FIX1 CHECKS PASSED
nohup bash -c "python3 $F/make_fix1_root_exp72.py && python3 $F/analyze_exp72.py --stage formal && python3 $F/audit_exp72.py --stage formal && python3 $F/export_exp72.py && echo EXP72-FIX1-DONE" > $MZX_ROOT/exp72_fix1.out 2>&1 &
tail -3 $MZX_ROOT/exp72_fix1.out                    # repeat until EXP72-FIX1-DONE
```

Send back `MZX/exports/experiment72_reprover_best_first_r4_fix1_results.zip`
and its `.sha256` file, and `exp72_fix1.out`.

The rest of this README describes revision 4 and is kept as it was.

**Revisions 3 and 4.** Two pilots ran on the same 8 roots, in artifact roots that are
kept unchanged. Both passed every check.
- Pilot 1 (`artifacts/v72/reprover_best_first`, 1,024 calls, 300 s) solved 2
  roots under every policy, one with a proof of two steps. The other 6 searches
  per policy stopped at the call limit after 105 to 170 s of Lean time.
- Pilot 2 (`artifacts/v72/reprover_best_first_r2`, 2,048 calls, 600 s) solved
  the same 2 roots and no other, after 210 to 342 s per unsolved search.

At one multi-step proof in 8 roots, 400 formal roots would likely give fewer than
the 60 multi-step proofs the decision needs. Doubling the budget did not help at
these roots, so revision 3 kept 1,024 calls and doubled the formal roots to
800. Its frame then showed that the test set has only 682 candidates (1,008 of
its 2,000 theorems have no traced tactic; 192 are in the Exp62 frame; 118
proofs cannot be located). Revision 4 therefore takes 640 formal roots: 408 of
the first 412 candidates qualified, so 648 roots leave a margin. At 1,024
calls, 640 roots should give 60% more solved roots than 400, in less time than
400 roots would need at the budget of the second pilot. The Lean time limit stays at 600 s, so the call limit binds
and the budget does not depend on the load of the server. Revision 4 runs in
`artifacts/v72/reprover_best_first_r4`, from the frame on; the root of
revision 3 holds only its frame and preflight and is kept.

Exp68, Exp70 and Exp71 searched with a fixed list of tactics and with the
authored proof inserted at every node. The review asked for a search that a
neural prover drives and that is not given the proof. Exp72 is that search.

- At every expanded node, the ReProver tactic generator
  (`kaiyuy/leandojo-lean4-tacgen-byt5-small`, the model files of Exp67)
  proposes tactics by beam search with 64 beams.
- The open node with the highest sum of tactic log-probabilities along its
  path is expanded next, as in LeanDojo's best-first prover.
- No authored step is used anywhere.

Three policies run at every root.

| policy | a new state is not added when |
|---|---|
| `none` | never (only cycles are rejected) |
| `text` | a node with the same text key was already created in the search |
| `both` | a node with the same text key and the same structure key was already created |

In every policy a new state whose both key equals that of an ancestor is
rejected. A merged state is dropped and the earlier node keeps its priority.

Proposals are cached per root and text key, in one sealed file per key, and
the three policies share them. States with equal keys therefore always get the
same candidates in the same order (the premise of Theorem 1), and
nondeterminism of the GPU cannot separate the policies. The model input is the
printed state of the first node that reached the key. Theorem 1 covers
breadth-first search, so for best-first search the result is empirical.

## Roots

A hash-ranked sample of LeanDojo Benchmark 4, random split, test set
(`leandojo_benchmark_4/random/test.json`, SHA-256 `9f84ac4c…`, as in Exp62 and
Exp68), without the 192 theorems of the Exp62 frame, restricted to tactic
proofs whose `by` block can be located in the source (so that a found proof
can be recompiled). `qualify_exp72.py` opens the candidates in rank order
through the Exp70 REPL, with the 30 s limit the search uses, and keeps those
whose initial state opens and has a structure key. The first 8 are the pilot
roots and the next 640 the formal roots. No tactic runs and the generator is
not used during the qualification.

## Search

- Budgets per search: 1,024 tactic calls, 256 expansions, 600 s of Lean time,
  30 s per tactic. The call limit is the one expected to bind (the pilots spent
  0.10 to 0.17 s of Lean time per call).
- Generation, session restarts and path replays are not charged to the 600 s;
  replayed tactics are not charged to the 1,024 calls. All are recorded.
- Proposals containing `sorry` or `admit` as a word, or code that leaves Lean
  (`run_tac`, `#eval`, `IO.FS`, …), are recorded and not run.
- After a tactic timeout the LeanDojo session is replaced and the path is
  replayed before the next tactic, as in Exp71.
- One fresh process per job, one job at a time, no retries. One generator
  server per stage serves all jobs; if it stops, the runner starts a new one
  before the next job and keeps its start receipt.

## Decision

Frozen before the formal stage, for `both` against `none`, in this order.

1. **Integrity.** Every job has one receipt, every found proof was recompiled,
   no authored step was used, and every expansion used the proposal file of its
   text key unchanged.
2. **Information.** `none` solves at least 60 roots with a proof of two or
   more steps.
3. **Coverage.** Over the roots that `none` solves, together with every
   incomplete pair, a loss is a root that `both` does not solve. The one-sided
   95% Wilson upper bound of the losses must be at most 0.05.
4. **Efficiency.** The paired saving of tactic calls (`none` minus `both`)
   must have a positive one-sided 95% lower bound, over at least 600 of the 640
   roots.

A root counts as solved only if the found proof recompiles in its source file
with no error, no `sorry` and no `sorryAx`. The same decision is also computed
with search-level solves. Reported without a decision: `text` against `none`
and against `both`, the gains of `both`, expansions, calls to the first proof
at roots both policies solve, merged children and how many of them differ from
the kept node in structure or in printed text, proposal files generated and
reused, generation time, Lean time and wall clock.

## Requirements

Use **gpuserver01**, where Exp68, Exp70 and Exp71 ran (the Exp67 generation
environment is on the other server and is not used). Nothing is installed or
changed globally.

- **Lean side.** The conda environment `leandojo_v2_env` (LeanDojo 4.20.0),
  the traced mathlib4 checkout of Exp62 to Exp71
  (`~/.cache/lean_dojo/leanprover-community-mathlib4-29dcec07…/mathlib4`, or set
  `EXP72_MATHLIB_REPO`), and the Exp70 REPL build in
  `MZX/artifacts/v70/structure_key_search/repl` (receipt SHA-256 `d49df546…`,
  or set `EXP72_REPL_ROOT`).
- **Generator side.** The environment `MZX/exp72_gen_env` on gpuserver01
  (Python 3.13.5 of the base miniconda, PyTorch 2.6.0+cu124, transformers
  4.57.6, NumPy 2.2.6, as in Exp67), or set `EXP72_GENERATOR_PYTHON`. The model
  folder `MZX/models/reprover_byt5_small`, copied from the Exp67 server (or set
  `EXP72_MODEL_DIR`). The freeze and the server check the SHA-256 of every model
  file against the value Exp67 recorded (`b1f743af…`).
- **Inputs.** `MZX/leandojo_benchmark_4/random/test.json` and
  `MZX/exports/experiment62_multistep_solvable_search_fix1_results.zip`
  (SHA-256 `b2960650…`), or the zip directly in `MZX`.
- **GPU.** One GPU for the generator (ByT5-small, float32, a few GB). GPU 0 of
  gpuserver01 is used by another job; `exp72_vars.sh` sets
  `CUDA_VISIBLE_DEVICES=1`, and the start receipt of every generator records it.
- **No other Lean experiment** should run on the server during steps 5 and 8,
  and the load should be low (check `uptime`).

## Run order

All commands run from `/home/music/mzz/MZX` on gpuserver01. The file
`MZX/exp72_vars.sh` written for revision 1 is used again; only `EXP72_ROOT`
and `P` change. Every new shell starts with the first two lines.

```bash
conda activate leandojo_v2_env
source /home/music/mzz/MZX/exp72_vars.sh
export EXP72_ROOT=$MZX_ROOT/artifacts/v72/reprover_best_first_r4
P=$MZX_ROOT/experiment72_reprover_best_first_r4
```

Once, to make the change permanent:

```bash
sed -i 's#artifacts/v72/reprover_best_first_r3$#artifacts/v72/reprover_best_first_r4#; s#experiment72_reprover_best_first_r3$#experiment72_reprover_best_first_r4#' $MZX_ROOT/exp72_vars.sh
cat $MZX_ROOT/exp72_vars.sh
```

```bash
cd /home/music/mzz/MZX
unzip -o experiment72_reprover_best_first_r4.zip

# 0. Tests without Lean or GPU (under a minute)
python3 $P/tests/test_exp72_static.py
python3 $P/tests/fake_pipeline/harness.py

# 1. Ranked candidates from the benchmark (seconds); no Lean
python3 $P/build_exp72_frame.py

# 2. Generator check on GPU 1 (a minute); writes only preflight/
python3 $P/preflight_generator_exp72.py

# 3. Qualification in the background (about 1.5 hours, 648 roots); no tactic runs
mkdir -p $EXP72_ROOT/logs
nohup python3 $P/qualify_exp72.py > $EXP72_ROOT/logs/qualify.out 2>&1 &
tail -3 $EXP72_ROOT/logs/qualify.out

# 4. Freeze the pilot
python3 $P/freeze_exp72.py --stage pilot

# 5. Pilot search and recompilation in the background (about 1 hour)
uptime
bash $P/run_exp72_server_safe.sh pilot
tail -3 $EXP72_ROOT/logs/pilot.log          # repeat until EXP72-pilot-DONE

# 6. Pilot analysis and audit
python3 $P/analyze_exp72.py --stage pilot
python3 $P/audit_exp72.py --stage pilot
```

**Stop after step 6** and send the output of steps 1 to 6 and of the timing
line below. The formal stage takes about 2.5 to 3 days at the rate of the first
pilot (1,920 searches, most of them about 2.5 minutes). The number of formal roots
can still be lowered before the formal freeze (step 7); it cannot be changed
afterwards.

```bash
python3 -c "import json,glob,os,operator; rows=[json.load(open(f)) for f in glob.glob(os.environ['EXP72_ROOT']+'/pilot/execution/jobs/*.json')]; [print(r['target_id'], r['policy'], r['solved'], r['proof_length'], r['tactic_invocations'], r['expansions'], r['stop_reason'], round(r['policy_clock_seconds_descriptive'] or 0), round(r['generation_seconds_descriptive']), round(r['wall_clock_seconds_descriptive']), r['tactic_timeouts']) for r in sorted(rows, key=operator.itemgetter('target_id','policy'))]"
```

```bash
# 7. Freeze the formal stage (never overwrites)
python3 $P/freeze_exp72.py --stage formal

# 8. Formal search (1,920 jobs, about 2.5 to 3 days), then recompilation
bash $P/run_exp72_server_safe.sh formal 4

# 9. After EXP72-formal-DONE: analysis, independent audit, export
python3 $P/analyze_exp72.py --stage formal
python3 $P/audit_exp72.py --stage formal
python3 $P/export_exp72.py
```

## Monitor

```bash
tail -3 $EXP72_ROOT/logs/formal.log
python3 -c "import json; d=json.load(open('$EXP72_ROOT/formal/execution/progress.json')); print(d['completed_jobs'], '/', d['planned_jobs'], 'failures', d['operational_failures'], 'generator starts', d['generator_starts'])"
nvidia-smi --query-gpu=memory.used,utilization.gpu --format=csv
```

## Resuming

- **Qualification** can be started again; finished candidates are kept.
- **Search.** `run_exp72_server_safe.sh` can be started again; it continues
  with the next job and starts a new generator server. The job that was running
  when the process stopped is not rerun; it gets a failure receipt and counts as
  incomplete. Proposal files already written are kept and used.
- **Recompilation** can be started again; compiles with a receipt are kept.
- **Steps 1, 3, 4 and 7** refuse to overwrite what they wrote.

## Outputs

`$EXP72_ROOT` holds `frame/` (ranked candidates), `preflight/`,
`qualification/`, and per stage `frozen/`, `generator/` (start receipts and
server log), `proposals/<root>/<text key>.json`, `execution/`, `recompile/`,
`analysis/` and `audit/`, and `logs/`. The export is
`MZX/exports/experiment72_reprover_best_first_r4_results.zip` with its `.sha256`.

## What the audit checks

`audit_exp72.py` does not use the analysis code or the search worker.
- Every root is a ranked candidate in rank order with a qualification receipt
  that qualifies it with the recorded initial keys.
- Every search is replayed from its receipt and the proposal files with the
  audit's own priority queue: the node expanded at each step must be the one the
  queue gives, its proposals must be the file of its text key, the tactics run
  must be the proposals in order without the blocked ones, and every new state
  must be rejected, merged or added exactly as the policy says. A new LeanDojo
  session may start only after a timeout.
- Totals, coverage, savings and the comparison of `text` with `both` are
  recounted, and every recompiled file is checked against its source and its
  stored Lean output.

## A note on ReProver's own prover

As far as we know, ReProver's released best-first prover already keeps one
node per printed state, which is close to the `text` policy here (on raw
printed text rather than on the normalized text key). Please check this
against the ReProver source if it is on the server (`prover/proof_search.py`,
the dictionary of nodes keyed by the response); the paper will describe
ReProver's default accordingly.
