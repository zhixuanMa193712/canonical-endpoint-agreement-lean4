# Different Tactics, Same State: When Is Duplicate-State Pruning Safe in Automated Proof Search for Lean 4?

**Working draft.** The article and Online Resource 1 are under revision. Section and table numbers refer to this snapshot.

Reproducibility code v1.23.0 · Zhixuan Ma and Zhengwei Shen

The data series uses the original dataset title and [concept DOI](https://doi.org/10.5281/zenodo.22110050). The 11 earlier files come from [version 1.22.5](https://doi.org/10.5281/zenodo.23463036). Use the specific Zenodo version DOI and Git commit for the files you use.

## Find a result

Open the **[reviewer guide](REVIEWER_GUIDE.md)** or [Online Resource 1](docs/online_resource_1/Online_Resource_1_Draft.pdf). Start with a figure, table or theorem number. The summaries and Lean proofs are included here. You can inspect them without downloading the experiment archives.

| Article | Online Resource 1 | Open first |
|---|---|---|
| [Overview](REVIEWER_GUIDE.md#overview) · Figure 1 | S5.3 | [54 distinct tactics from 64 samples](figures_20261214/Fig1.pdf) |
| [RQ1](REVIEWER_GUIDE.md#rq1) · §2 and Appendix A | S7–S8 | [Lean declarations for Theorems 1–3](formalization/README.md) |
| [Methods](REVIEWER_GUIDE.md#methods) · §§3–5 | S1–S3 · Tables S1–S2 | [Samples, comparison keys and study IDs](review/EXPERIMENTS.md) |
| [RQ2](REVIEWER_GUIDE.md#rq2) · Table 1 · §§3.2–3.3 | S4.1–S4.2 · Tables S3–S5 | [40,111 pairs in the initial check](review/Exp69.json) and [intervals](posthoc/exp69_clustered.json) |
| [RQ2](REVIEWER_GUIDE.md#rq2) · §3.4 | S4.3 · Table S6 | [7/603 source states and 24/2,680 pairs](review/Exp73.json) |
| [RQ3](REVIEWER_GUIDE.md#rq3) · Table 2 · §§4.1–4.2 | S5.1–S5.2 · Tables S7–S9 | [Fixed tactics and proof positions](posthoc/posthoc_stricter_frequency_results.json) |
| [RQ3](REVIEWER_GUIDE.md#rq3) · Table 3 · §4.3 | S5.3 · Tables S10–S11 | [Sampling](posthoc/posthoc_stricter_frequency_results.json) and [beam search](review/Exp74.json) |
| [RQ3](REVIEWER_GUIDE.md#rq3) · §4.3 | S5.4 · Table S12 | [Identifiers shared across procedure groups](review/analysis/table_s17.json) |
| [RQ4](REVIEWER_GUIDE.md#rq4) · Table 4 · §§5.1–5.2 | S6.1–S6.2 · Table S13 | [Breadth-first search on 93 theorems](review/Exp71.csv) and [paired results](review/Exp71.json) |
| [RQ4](REVIEWER_GUIDE.md#rq4) · Table 5 · §5.3 | S6.3–S6.4 · Tables S14–S15 | [Best-first search on 631 complete pairs](review/analysis/search_checks.json) |

**Example.** For Table S6, open [Exp73.json](review/Exp73.json). The field `primary` counts source states. Under `cells`, select `class = strict`, `comparison = strict` and `group = any` to count pairs. For exact ZIP paths, see [records.csv](review/records.csv).

## Reproduce the results

1. From a clean checkout, run `shasum -a 256 -c SHA256SUMS.txt` or `sha256sum -c SHA256SUMS.txt`. FILES.json indexes the files except itself and the checksum list.
2. For Section 2 and Appendix A, run `cd formalization && sh verify.sh` in a separate shell. The pinned Lean 4.27.0 toolchain and Lake suffice. No GPU, result archive or Mathlib checkout is required for the proofs.
3. See [Online Resource 1](docs/online_resource_1/Online_Resource_1_Draft.pdf) for protocols and results. Section S3.3 explains the Exp66 audit flag. Section S7 lists the replication materials and Section S8 provides counterexamples and an alternative proof argument. The monochrome [Figure 1](figures_20261214/Fig1.pdf) is accompanied by its LaTeX source.
4. For a full checksum check, download the 25 dataset files, including the 11 inherited files. For individual analyses, download only the archives listed in the reviewer guide. Open REPRODUCTION.md in Replication_Guide_v1.23.0.zip for the three companion checks. Use [posthoc/README.md](posthoc/README.md) for the archived analyses. RESULTS.json lists the following 10 result archives.

| Result archive | Role | Bytes |
|---|---|---:|
| `experiment65_strict_reexecution_fix1_results.zip` | Fixed tactics at sampled states | 16,108,774 |
| `experiment66_intermediate_roots_fix1_results.zip` | Fixed tactics at later steps | 264,960,879 |
| `experiment67_model_candidates_results.zip` | Sampled neural candidates | 170,684,234 |
| `experiment69_key_continuation_fix1_results.zip` | One-step comparison tests | 207,847,592 |
| `experiment71_fixed_list_search_results.zip` | Breadth-first search | 13,072,001 |
| `experiment72_reprover_best_first_r4_fix1_results.zip` | Best-first search, revision 4 fix1 | 109,388,491 |
| `experiment73_strict_key_new_states_results.zip` | Held-out states | 311,882,629 |
| `experiment74_reprover_beam_candidates_fix1_results.zip` | ReProver beam candidates | 95,821,726 |
| `experiment68_search_policies_results.zip` | Input to subsequent searches | 10,475,915 |
| `experiment70_structure_key_search_results.zip` | Input to subsequent searches | 11,453,180 |

**Exp66 fix1 audit exception.** The original `audit/audit.json` records `audit_passed: false`. Of 17 checks, only `fix1_only_expected_differences` failed. The comparison of 350 rows flagged one unexpected difference at `strict_frame:67ec60342f5a68f10d74` for `aesop?`. Both nested simp calls reached the 200,000-heartbeat limit. The reported location under the earlier criterion changed from `whnf` to `isDefEq`. The lenient diagnostic changed from 300 to 303 bytes and its SHA-256 changed. Both runs recorded failure under both criteria. The primary recount and row seals passed. The original flag, comparison report and corrected execution rows are preserved. A successful checksum verification does not override this audit result.

## Search proofs

Theorem1.lean, Corollary.lean and Weaker.lean prove the main results. Ancestor.lean covers a baseline that also rejects matches with ancestors. AncestorChoice.lean treats arbitrary representatives when both checks use the same key. AncestorChecks.lean includes a counterexample for a finer ancestor test. The proofs establish properties of deterministic FIFO search. They do not verify the Python implementation, wall-clock behavior, or universal safety of the measured comparisons. SuccessorClasses.lean proves Theorem 3 and verifies Example 2. RepresentativeExamples.lean verifies the two examples in Section S8.2. The shortest-proof argument in Section S8.3 is separate from the mechanized proofs. All ten modules are in `formalization/`.

## Frozen experiments

For each result archive, remove the suffix `_results.zip` to obtain its directory under `source_packages/`. Extract each archive separately. Follow the matching README_SERVER.md and the command-line help for analysis and audit. Preserve the original directory structure and input dependencies. Run scripts on working copies. The exported result archives include the corresponding frozen code. For input reconstruction and checkout checks, follow [the corrected input instructions](review/REPRODUCTION.md). The frozen scripts preserve their original paths and hashes.

The fixed and neural tactic studies use Lean 4.27.0. The LeanDojo searches use the versions in their own packages. Regenerating model proposals requires separate model access and hardware. No model weights are included.

## Correction layer of the earlier version

Original execution archives are not rewritten. The additional `paper_v1.21`
correction layer is required for the final external-study values: 355/512
(69.34%) full-panel roots and 141/512 (27.54%) genealogy-deduplicated roots in
the 32-repository frame. Original archived summaries contain the old
lexical-head labels (277/512 under the full panel); reproducing their audit alone
does not validate the corrected numbers. See
[`paper_v1.21/CORRECTION_NOTE.md`](paper_v1.21/CORRECTION_NOTE.md). The multistep
comparison supplies the authored steps to every policy on roots with
known proofs; it does not evaluate autonomous tactic generation. The post hoc
analyses in `review_analyses_20261017/` (see its README) execute no Lean code.

## Layout

- `paper_v1.21/`: exact correction script, corrected root rows, summaries, figure
  source, and an English correction note. `REVISION_NOTES.md` there and
  `docs/v1.22_changes.md` are historical internal notes in Chinese, kept unchanged
  for provenance.
- `source_packages/`: original-name execution modules, including final Exp62 fix1 and Exp63/64,
  and since revision 1.23.0 the code packages of Exp65 to Exp74.
- `historical_code/`: earlier execution/analysis modules retained for provenance.
- `portable_audit/`: older path-portability layer; its audit is not the corrected analysis.
- `docs/supplement/`: Markdown sources of Online Resource 1 of the earlier version of the
  manuscript (study map, variables, claims, manifests and reproduction order), kept unchanged.
- `docs/`: licence references and a 52-candidate provenance inventory.
- `reproduce_correction.py`: temporary-directory reproduction of final corrections.
- `figures_20261016/`: figures of the earlier version (redrawn 16 October 2026), their
  scripts and a record of every plotted value; inputs identical to `figures_20261008/`.
- `figures_20261008/`: the 8 October figure assets, plotting sources and numerical inputs.
- `reproduce_figures.py`: portable wrapper for the four figures and Figure S1.

## Offline reproduction of the earlier correction

Use Python 3.11+ and NumPy 2.3.5 (the correction environment).
Install `requirements-analysis.txt` in a separate environment, then run:

```bash
python3 reproduce_correction.py --artifacts /absolute/path/to/zenodo/artifacts
```

`zenodo/artifacts/` is obtained by extracting `zenodo_upload_v1.22.2_licensed.zip`
from the Zenodo record above. The script launches no Lean processes and downloads
no repositories. It checks the three input archive hashes, executes the unchanged
correction script in a new temporary workspace, compares five JSON/JSONL outputs
with the bundled final outputs, and writes a receipt. Outputs must be
byte-identical, except that the recorded `numpy_version` field may differ when a
NumPy version other than 2.3.5 is used; the receipt records which comparison
applied. Input archives and bundled results are not modified.

The 11 inherited files are covered by the dataset manifest.
The historical `paper_v1.21/figure4.py` is not the current manuscript figure pipeline.
For the figures of the earlier version, see figures_20261016/README.md; `reproduce_figures.py` rebuilds
the numerical inputs and the 8 October drawings (figures_20261008/README.md). The
order is method, confirmation, external replication, and sensitivity/repeat execution.

## Optional full execution

Historical source uses original sibling-directory names. Stage the contents of
`source_packages/` in a separate workspace and follow the specific final package
README. Set MZX_ROOT there, not to this GitHub repository. Do not execute every
historical driver or overwrite frozen outputs. Lean/toolchains, benchmark data,
and repository dependencies must be acquired separately at their pinned commits.
The lightweight analysis requirements are not a full Lean execution environment.
Full execution has not been rerun for this packaging task.

## Licence and citation

See `LICENSE_STATUS.md`. No blanket third-party relicensing is intended.
Author metadata, the archived DOIs and the preferred citation are in `CITATION.cff`;
the dataset citation is also in `CITATION_DATASET.txt`.
Technical archive labels are provenance identifiers, not additional experiments.

## Licence supplement 1.22.1

Read THIRD_PARTY_NOTICES.md. Fixed-commit licences, upstream NOTICE files and source-file attribution now accompany the unchanged experiment archives. This supplement changes packaging, not the manuscript or experimental results.

## Original software licence, version 1.22.2

Copyright 2026 Zhixuan Ma (马梽轩) and Zhengwei Shen (沈政伟). Original software contributions are licensed under Apache-2.0; see LICENSE and SOFTWARE_LICENSE_SCOPE.md. Third-party content retains upstream terms; original data organization and documentation remain CC BY 4.0.
