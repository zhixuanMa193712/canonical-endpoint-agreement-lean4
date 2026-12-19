# Experiment 74: duplicate states among ReProver's beam-search proposals

## Correction fix1

The execution of the first root finished (`EXP74 END ... remaining=0`), but its
analysis stopped with `KeyError: 'initial_endpoint'`. A chunk row written after
a failed Lean process, or after the target was not found, has no such field,
and the frozen analysis read it from every row. It wrote nothing.

- **The fix.** The analysis reads `initial_endpoint` only where a row has it.
  Such rows were already ineligible under both rules, so no eligible root
  changes. The analysis now also reports the outcome of every row.
- **What is unchanged.** Every file that generated, froze or executed anything
  is byte for byte the frozen one. `experiment74_fix1.py` checks this against
  the frozen protocol before anything is read. Only the analysis, the audit,
  the export, the static test and this README differ from the first package.
- **The roots.** The first root, `artifacts/v74/reprover_beam_candidates`, is
  kept and only read. `make_fix1_root_exp74.py` copies it, except its analysis
  and audit, to `artifacts/v74/reprover_beam_candidates_fix1`, and records every
  copied file with its SHA-256 in `fix/fix1_receipt.json`. Nothing is executed
  again.
- **The checks.** The analysis refuses a fix1 root whose copied files changed.
  The audit also checks that every copied file still equals its original in the
  first root.

### Commands for fix1

```bash
cd /home/music/mzz/MZX
unzip -o experiment74_reprover_beam_candidates_fix1.zip
source ~/mzz/MZX/exp_env.sh
export EXP74_ROOT=$MZX_ROOT/artifacts/v74/reprover_beam_candidates
F=$MZX_ROOT/experiment74_reprover_beam_candidates_fix1

python3 $F/tests/test_exp74_static.py      # seconds; ends with EXP74 FIX1 STATIC TESTS PASSED
python3 $F/make_fix1_root_exp74.py         # copies the first root (minutes; needs its size plus 5 GB free)
python3 $F/analyze_exp74.py                # a few minutes
python3 $F/audit_exp74.py                  # must print "audit_passed": true
python3 $F/export_exp74.py
```

Send back `MZX/exports/experiment74_reprover_beam_candidates_fix1_results.zip`
and its `.sha256` file.

The rest of this README describes the first run and is kept as it was.

Exp67 sampled 64 tactics per root from ReProver at temperature 1.0. ReProver's
own prover does not sample; it proposes tactics by beam search. The review
asked whether duplicate states are as frequent among the proposals a prover
actually uses. Exp74 answers that question at the same roots.

- **Roots and states.** The 958 formal roots and the 20 pilot roots of Exp67,
  copied byte for byte from the Exp67 results archive. The generator sees
  exactly the states it saw in Exp67.
- **Model.** `kaiyuy/leandojo-lean4-tacgen-byt5-small`, the model files of
  Exp67 (SHA-256 of all files `b1f743af…`), float32, input truncated at 2,300
  bytes, at most 512 new bytes.
- **Beam search.** At every root, six separate beam searches with 2, 4, 8, 16,
  32 and 64 beams. Each returns as many sequences as beams. There is no
  sampling and the length penalty is 0, as in ReProver's prover. A width's
  output is not a prefix of a wider one, so every width is its own search.
- **Candidates.** The six outputs are merged into one list per root, read
  from the widest down. Outputs that agree after collapsing white space are one
  candidate. Every candidate records its rank in each width that produced it,
  so the candidates of any width can be recovered. Empty outputs and outputs
  that would run programs (`#eval`, `run_tac`, `IO.FS`, …) are counted and
  dropped. The candidates are frozen before Lean sees them.
- **Execution.** As in Exp67. The Exp65 measurement program, version 2
  (SHA-256 `0412ad1a…`, the version Exp67 used), runs 32 candidates per Lean
  process at their root. Every candidate is checked under the archived and the
  strict rule.

## Measures

For each root and width, over the candidates of that width:

- **k**, the candidates that succeed and reach a changed state with goals left;
- **u**, the distinct states among them;
- **the duplicate share** (k − u) / k;
- **the nonterminal positive rate**, whether two different candidates reach the
  same changed state with goals left.

States are compared by the text key, the structure key, and both keys
together. The primary result is width 64 under the strict rule, with
repositories weighted equally and two-level bootstrap intervals. Reported
without a decision are the curve over the six widths, the paired difference
per root between 64 beams and the 64 samples of Exp67 (Exp67's own rows at the
same roots, same measurement program), the composition of the duplicates, the
saved calls, and the lenient rule.

## Requirements

Use the server where Exp67 ran. Nothing is installed or changed globally.

- **Package.** Unzip into `/home/music/mzz/MZX`, which gives
  `MZX/experiment74_reprover_beam_candidates`.
- **Earlier results.** `MZX/exports/experiment67_model_candidates_results.zip`
  (SHA-256 `fc117474…`) and `MZX/exports/experiment65_strict_reexecution_results.zip`
  unchanged. The Exp65 artifact root with its 36 checkouts
  (`MZX/artifacts/v65/strict_reexecution`, or set `EXP65_ROOT`).
- **Generation.** The Exp67 environment `MZX/exp67_env` (PyTorch 2.6.0,
  transformers 4.57.6) and the model folder `MZX/models/reprover_byt5_small`
  (or set `EXP74_MODEL_DIR`). The generation checks the SHA-256 of every model
  file against the value Exp67 recorded. One GPU; ByT5-small needs a few GB.
- **Lean side.** `python3` with the standard library, and up to about 6 GB per
  parallel Lean process, as in Exp67.
- **No other Lean experiment** should run during steps 5 and 10. Steps 3 and 7
  use only the GPU and may run while Lean is busy.

## Run order

All commands run from `/home/music/mzz/MZX`.

```bash
cd /home/music/mzz/MZX
unzip -o experiment74_reprover_beam_candidates.zip
source ~/mzz/MZX/exp_env.sh
export EXP65_ROOT=$MZX_ROOT/artifacts/v65/strict_reexecution
export EXP74_ROOT=$MZX_ROOT/artifacts/v74/reprover_beam_candidates
P=$MZX_ROOT/experiment74_reprover_beam_candidates
V=$MZX_ROOT/exp67_env/bin/python

# 0. Static tests (seconds); no Lean, no GPU
python3 $P/tests/test_exp74_static.py

# 1. Verify the 36 Exp65 checkouts (seconds); must report 36 of 36
python3 $P/verify_exp74_checkouts.py

# 2. Copy the Exp67 roots and states (seconds)
python3 $P/build_exp74_inputs.py

# 3. Pilot generation at the 20 pilot roots (GPU, minutes)
$V $P/generate_exp74.py --set pilot

# 4. Pilot candidates (seconds)
python3 $P/build_exp74_candidates.py --set pilot

# 5. Strict unit tests and the pilot in Lean (under an hour)
python3 $P/preflight_exp74.py --jobs 12
```

**Stop after step 5** and send the output of steps 0 to 5. The pilot reports
the seconds per root of each width, the number of candidates per root, and how
many candidates parse, run and succeed strictly. The generation and the
candidate rules may change only at this point; after step 6 they are fixed.

```bash
# 6. Freeze the generation (never overwrites)
python3 $P/freeze_exp74_generation.py

# 7. Formal generation in the background (GPU, a few hours; the pilot gives the rate)
nohup $V $P/generate_exp74.py --set formal > $EXP74_ROOT/generate.out 2>&1 &
tail -2 $EXP74_ROOT/generate.out             # repeat until generation_complete is printed

# 8-9. Formal candidates, then freeze the protocol (never overwrites)
python3 $P/build_exp74_candidates.py --set formal
python3 $P/freeze_exp74.py --jobs 12

# 10. Lean execution in the background (several hours to a day)
bash $P/run_exp74_server_safe.sh

# 11. After "EXP74 END ... remaining=0" in logs/run.log: analysis, independent audit, export
python3 $P/analyze_exp74.py
python3 $P/audit_exp74.py
python3 $P/export_exp74.py
```

If `generation_complete` is false after step 7, run step 7 again. Finished
roots are kept and only roots with an error are generated again.

## Monitor

```bash
date; nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv
pgrep -af '[g]enerate_exp74|[r]un_exp74|[l]ake env lean' | cut -c1-150 | head
tail -n 3 $EXP74_ROOT/generate.out 2>/dev/null; tail -n 3 $EXP74_ROOT/logs/run.log 2>/dev/null
free -g; df -h $EXP74_ROOT
```

## Rules after freezing

As in Exp65 and Exp67.

- **One attempt per chunk.** A claim is written before a chunk starts. A claim
  without a row at restart is recorded as interrupted and is not retried.
- **Killed processes.** A chunk whose Lean process was killed by a signal is
  executed once more, after the parallel pass, alone. Timeouts and every other
  outcome are final.
- **Fixes after freezing.** If a defect in the execution or recording code is
  found, the frozen root is kept. The fix is frozen again under a new root with
  a `_fix1` suffix.
- **What never changes.** The beam outputs, the candidates and the strict rule.

## What the audit checks

`audit_exp74.py` does not use the analysis code or the candidate functions of
the protocol.

- The candidate list of every root is rebuilt from the six beam outputs with
  the audit's own statement of the rule and must equal the frozen list. Every
  beam output must have the SHA-256 its candidates record.
- Every chunk has a sealed row or an interruption record, and every row holds
  the frozen candidates of its chunk in order.
- For every width, frame, arm and representation, the number of roots and the
  strict nonterminal positive rate are recounted and compared with the
  analysis.

## What to send back

`MZX/exports/experiment74_reprover_beam_candidates_results.zip` and its
`.sha256` file. The model weights are not included; the generation protocol
identifies them by repository, revision and the SHA-256 of every file.
