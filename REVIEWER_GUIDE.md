# Reviewer guide

**Working draft.** The article and Online Resource 1 are under revision. Section and table numbers refer to this snapshot.

Find a result by its number in the article or in [Online Resource 1](docs/online_resource_1/Online_Resource_1_Draft.pdf). Each entry lists the file to open and the field or Lean declaration to search for. Page numbers refer to the supplement.

For a first check, use the summaries included here. Full experiment archives are needed only to inspect individual records or recompute results from raw data.

[Overview](#overview) · [RQ1](#rq1) · [Methods](#methods) · [RQ2](#rq2) · [RQ3](#rq3) · [RQ4](#rq4) · [Archive paths](#archives)

The archive field `strict_frame` identifies the 32-project sample. `case_series` identifies the four formalizations. In the prevalence files, `both` means agreement of both keys. The success criterion is a separate field.

## Overview

| Article | Online Resource 1 | Open first | What to check |
|---|---|---|---|
| Figure 1 · §1 | [S5.3 · p. 11](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=11) | [Fig1.pdf](figures_20261214/Fig1.pdf)<br>[Fig1.tex](figures_20261214/Fig1.tex)<br>[records.csv](review/records.csv) | **Worked Lean example.** Search for 78a37a6161188714f480. The two execution files contain 32 and 22 distinct proposals for the same state. [Exp67](#exp67) |

## RQ1

| Article | Online Resource 1 | Open first | What to check |
|---|---|---|---|
| Definition 1 and Definition 2 · §§2.1–2.2 | [S7 · p. 17](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=17) | [Theorem1.lean](formalization/Theorem1.lean) | **State keys and safety.** Model.key defines the key. Laws separates completion, candidate order and safety for listed tactics. |
| Theorem 1 · §2.3 · A.2 | [S7 · p. 17](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=17) | [Theorem1.lean](formalization/Theorem1.lean) | **The first proof within budget.** Find theorem1_paper and theorem1_limits. The returned proof records the tactic sequence, expansions and calls. |
| Corollary 1 · §2.3 · A.3 | [S7, S8.1 · p. 18](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=18) | [Corollary.lean](formalization/Corollary.lean)<br>[AncestorChoice.lean](formalization/AncestorChoice.lean) | **Choice of a sibling representative.** Find corollary1 and corollary1_search. The second file covers ancestor checks with the same key. |
| Definition 3 · Theorem 2 · §2.4 · A.2 | [S7, S8.2 · p. 18](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=18) | [Weaker.lean](formalization/Weaker.lean) | **One-sided idle steps.** Find IdleSafe and theorem2. |
| Definition 4 · Proposition 1 · §2.4 · A.2 | [S7, S8.2 · p. 18](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=18) | [Weaker.lean](formalization/Weaker.lean) | **Equivalent behavior.** Find Beh, SoundKey and proposition1. The relation compares candidates by position. |
| Theorem 3 · Example 2 · §2.5 · A.1 | [S7 · p. 17](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=17) | [SuccessorClasses.lean](formalization/SuccessorClasses.lean) | **Classes reachable in one step.** Find transfer_iff, theorem3 and theorem3_limits. For Example 2, see separation and tinyWin. |
| Appendix A.3 | [S8.1 · p. 18](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=18) | [Ancestor.lean](formalization/Ancestor.lean)<br>[AncestorChecks.lean](formalization/AncestorChecks.lean) | **Finer ancestor checks.** Find conclusion for the guarantee and finer_counterexample for the six-call budget. |
| §2.4 · Appendix A.3 | [S8.2 · p. 18](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=18) | [RepresentativeExamples.lean](formalization/RepresentativeExamples.lean) | **Two counterexamples without ancestor checks.** Find idleExample and behaviorExample. Changing representatives can require one more call. |
| §2.5 · Appendix A.1 | [S8.3 · p. 18](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=18) | [Online_Resource_1_Draft.pdf](docs/online_resource_1/Online_Resource_1_Draft.pdf) | **Alternative shortest-proof argument.** See the written argument on page 18. The Lean development uses a different proof. |

## Methods

| Article | Online Resource 1 | Open first | What to check |
|---|---|---|---|
| §§3.1, 4.1–4.3, 5.1–5.3 | [S1.1–S1.2 · Table S1 · p. 1](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=1) | [EXPERIMENTS.md](review/EXPERIMENTS.md)<br>[project_selection.csv](review/project_selection.csv)<br>[archive_index.csv](review/archive_index.csv) | **Samples and units of analysis.** Look up the study ID and project. Distinguish 932 eligible states from the 579 first and 330 later steps with a confirmed position. [Exp65](#exp65) [Exp66](#exp66) [Exp67](#exp67) [Exp69](#exp69) [Exp71](#exp71) [Exp72](#exp72) [Exp73](#exp73) [Exp74](#exp74) |
| §3.1 | [S2.1–S2.2 · Table S2 · p. 3](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=3) | [Exp65.json](review/Exp65.json)<br>[EXPERIMENTS.md](review/EXPERIMENTS.md) | **Recovery and the strict success criterion.** Use cells and paired_changes under strict_frame or case_series. Compare the earlier and strict criteria on the same eligible states. [Exp65](#exp65) |
| §§3.1, 3.4, 5.1 | [S2.3 · p. 3](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=3) | [DATA_DICTIONARY.md](review/DATA_DICTIONARY.md)<br>[EXPERIMENTS.md](review/EXPERIMENTS.md) | **Text, structure and the stricter comparison.** Use the original normalization for the prevalence and search studies. For the revised comparison, see endpoint_keys in experiment73_protocol.py. [Exp65](#exp65) [Exp73](#exp73) |
| §§3.2, 3.4, 4, 5 | [S3.1–S3.2 · p. 4](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=4) | [CHANGELOG.md](review/CHANGELOG.md)<br>[Exp71.json](review/Exp71.json)<br>[Exp72.json](review/Exp72.json) | **Uncertainty and decision rules.** Use decisions for efficiency and verified coverage. The two searches use different loss denominators. [Exp71](#exp71) [Exp72](#exp72) |
| §§3.1, 4.2, 5.3 | [S3.3 · p. 4](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=4) | [AUDIT.md](review/AUDIT.md)<br>[Exp66_diagnostic.json](review/evidence/Exp66_diagnostic.json) | **Audit qualifications.** Exp66 fix1 retains audit_passed = false for one changed timeout diagnostic. The Exp72 audit relied on recorded counts for 21 runs. [Exp66](#exp66) [Exp72](#exp72) |
| Appendix A · Data and code availability | [S7 · p. 17](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=17) | [README.md](formalization/README.md)<br>[verify.sh](formalization/verify.sh)<br>[Verification.log](formalization/Verification.log)<br>[REPRODUCTION.md](review/REPRODUCTION.md)<br>[runtime.csv](review/runtime.csv) | **Replication and toolchains.** Use Lean 4.27.0 and run sh verify.sh from formalization/. The replication instructions give the input archives for each offline check. |

## RQ2

| Article | Online Resource 1 | Open first | What to check |
|---|---|---|---|
| Table 1 · §3.2 | [S4.1 · Table S3 · p. 5](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=5) | [Exp69.json](review/Exp69.json)<br>[exp69_clustered.json](posthoc/exp69_clustered.json) | **One-step failures on the initial sample.** Use cells with group = any for Table 1. Use programs, model and names separately for S3. Clustered intervals are under all_failures → cluster_95 in the second file. [Exp69](#exp69) |
| §3.3 | [S4.2 · Table S4 · p. 6](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=6) | [Table_S4_cases.csv](review/Table_S4_cases.csv)<br>[Exp69.json](review/Exp69.json) | **Seven counterexamples.** Match the table row, pair_id and next tactic in the CSV to confirmation.jsonl. The examples field contains selected proof states. [Exp69](#exp69) |
| §3.3 | [S4.2 · Table S5 · p. 7](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=7) | [exp69_posthoc_classification.json](posthoc/exp69_posthoc_classification.json) | **Idle steps and numbering differences.** Compare failing_pairs and remaining_pairs in pairs. Only the idle-step exclusion follows from Definition 3. [Exp69](#exp69) |
| §3.4 | [S4.3 · Table S6 · p. 7](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=7) | [Exp73.json](review/Exp73.json)<br>[exp73_source_sensitivity.json](review/analysis/exp73_source_sensitivity.json) | **Revised key on new states.** For 7/603 states and the 2.1% bound, open primary. For 24/2,680 pairs, filter cells by class = strict, comparison = strict and group = any. The sensitivity analysis is separate. [Exp73](#exp73) |
| §3.4 | [S4.3 · p. 8](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=8) | [Exp73_followups.json](review/Exp73_followups.json) | **Agreement beyond one step.** Use studies for the additional step on new states (3/299). The earlier textual failures are under push_diverged_within_two_steps. [Exp73](#exp73) |

## RQ3

| Article | Online Resource 1 | Open first | What to check |
|---|---|---|---|
| Table 2 · §4.1 | [S5.1 · Table S7 · p. 9](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=9) | [Exp65.json](review/Exp65.json)<br>[posthoc_stricter_frequency_results.json](posthoc/posthoc_stricter_frequency_results.json)<br>[Online_Resource_1_Draft.pdf](docs/online_resource_1/Online_Resource_1_Draft.pdf) | **Fixed tactics and the shorter list.** Table S7 lists the 23 tactics. For the stricter rate in 32 projects, open exp65 → strict_frame → cells → full\|both\|head in the second file. The count is 303/508 and the project mean is 59.6%. [Exp65](#exp65) |
| §4.1 | [S5.1 · Table S8 · p. 10](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=10) | [random_lists_posthoc_out.json](posthoc/random_lists_posthoc_out.json) | **Random-list controls.** Use strict_frame for 32 projects and case_series for four. Compare the selected short list with 18 random tactics under textual comparison. [Exp65](#exp65) |
| §4.2 | [S5.2 · Table S9 · p. 10](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=10) | [Exp66.json](review/Exp66.json)<br>[posthoc_stricter_frequency_results.json](posthoc/posthoc_stricter_frequency_results.json) | **First and later steps.** Compare start and middle under exp66. The comparison by position excludes the 23 unmarked states. [Exp65](#exp65) [Exp66](#exp66) |
| Table 3 · §4.3 | [S5.3 · Table S10 · p. 11](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=11) | [posthoc_stricter_frequency_results.json](posthoc/posthoc_stricter_frequency_results.json)<br>[Exp67.json](review/Exp67.json)<br>[Exp74.json](review/Exp74.json) | **Sampling and beam search.** For sampling, use exp67 → strict_frame → summaries. For 64 beams, select source = 64, criterion = strict and representation = both in Exp74. Compare project means for prevalence and duplicate share separately. [Exp67](#exp67) [Exp74](#exp74) |
| §4.3 | [S5.3 · Table S11 · p. 12](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=12) | [Exp74.json](review/Exp74.json)<br>[Exp67.json](review/Exp67.json) | **ReProver beam widths.** Open strict_frame → width_curve → start\|text. The last row of S11 uses ReProver sampling from Exp67. [Exp74](#exp74) [Exp67](#exp67) |
| §4.3 | [S5.4 · Table S12 · p. 13](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=13) | [table_s17.json](review/analysis/table_s17.json)<br>[posthoc_neural_procedure_results.json](posthoc/posthoc_neural_procedure_results.json) | **Shared procedures and identifiers.** The historical filename table_s17 refers to current Table S12. D_over_cross_group_pct uses D/(D+E). For all classes, see results → strict_frame → prespecified → both. [Exp67](#exp67) [Exp74](#exp74) |

## RQ4

| Article | Online Resource 1 | Open first | What to check |
|---|---|---|---|
| Table 4 · §§5.1–5.2 | [S6.1–S6.2 · Table S13 · p. 14](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=14) | [Exp71.csv](review/Exp71.csv)<br>[Exp71.json](review/Exp71.json)<br>[search_checks.json](review/analysis/search_checks.json) | **Breadth-first search.** Compare full with sibling_both and global_both. Both retained all 85 baseline successes. The sequence check covered 83 cases. See representatives for the textual variant. [Exp71](#exp71) |
| Table 5 · §5.3 | [S6.3 · Table S14 · p. 16](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=16) | [search_checks.json](review/analysis/search_checks.json)<br>[Exp72.json](review/Exp72.json)<br>[Exp72.csv](review/Exp72.csv) | **Best-first search and proof loss.** For 0.49% savings use exp72 → both and 631 complete pairs. For the 6.6% upper bound use decisions → both → verified → coverage. The CSV covers all 640 theorems. [Exp72](#exp72) |
| §5.3 | [S6.3 · Table S15 · p. 16](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=16) | [Exp72.json](review/Exp72.json)<br>[AUDIT.md](review/AUDIT.md) | **Stopping reasons before recompilation.** Open policy_metrics → stops for each policy. The audit lists the nine incomplete pairs. Only one loss was observed among complete pairs. [Exp72](#exp72) |
| §§4.3, 5.1, 5.3 | [S6.4 · p. 17](docs/online_resource_1/Online_Resource_1_Draft.pdf#page=17) | [posthoc_stricter_frequency_results.json](posthoc/posthoc_stricter_frequency_results.json)<br>[Exp74.json](review/Exp74.json)<br>[Exp71.json](review/Exp71.json)<br>[Exp72.json](review/Exp72.json) | **Potential and observed savings.** Use saved_calls_mean for the hypothetical next level. Use decisions → policy → efficiency → relative_saving_over_complete_pairs for measured savings. [Exp67](#exp67) [Exp74](#exp74) [Exp71](#exp71) [Exp72](#exp72) |

## Archives

For each study, the first path below is inside the named Zenodo ZIP. The code paths are relative to the GitHub repository or `GitHub_release_v1.23.0.zip`. See [records.csv](review/records.csv) for full member paths and checksums. The review copies of the eight experiment summaries are byte-identical to their archive members.

Use the corrected runs where indicated. Exp68 and Exp70 supply inputs for the searches. The corrected archives include the historical comparison reports. The full earlier Exp65 and Exp66 runs are omitted. For the complete list, see [archive_index.csv](review/archive_index.csv).

### Exp65

- **Zenodo**　`experiment65_strict_reexecution_fix1_results.zip`
- **Summary**　`artifacts/v65/strict_reexecution_fix1/analysis/summary.json` → [Exp65.json](review/Exp65.json)
- **Record**　`artifacts/v65/strict_reexecution_fix1/analysis/root_table.jsonl`
- **Record**　`artifacts/v65/strict_reexecution_fix1/audit/audit.json`
- **Record**　`artifacts/v65/strict_reexecution_fix1/frame/repositories.json`
- **Code**　[source_packages/experiment65_strict_reexecution_fix1/analyze_exp65.py](source_packages/experiment65_strict_reexecution_fix1/analyze_exp65.py)
- **Code**　[source_packages/experiment65_strict_reexecution_fix1/experiment65_protocol.py](source_packages/experiment65_strict_reexecution_fix1/experiment65_protocol.py)
- **Code**　[source_packages/experiment65_strict_reexecution_fix1/Experiment65StrictWorker.lean](source_packages/experiment65_strict_reexecution_fix1/Experiment65StrictWorker.lean)

### Exp66

- **Zenodo**　`experiment66_intermediate_roots_fix1_results.zip`
- **Summary**　`artifacts/v66/intermediate_roots_fix1/analysis/summary.json` → [Exp66.json](review/Exp66.json)
- **Record**　`artifacts/v66/intermediate_roots_fix1/analysis/root_table.jsonl`
- **Record**　`artifacts/v66/intermediate_roots_fix1/audit/audit.json`
- **Record**　`artifacts/v66/intermediate_roots_fix1/frame/repositories.json`
- **Record**　`artifacts/v66/intermediate_roots_fix1/frame/selection.json`
- **Code**　[source_packages/experiment66_intermediate_roots_fix1/analyze_exp66.py](source_packages/experiment66_intermediate_roots_fix1/analyze_exp66.py)
- **Code**　[source_packages/experiment66_intermediate_roots_fix1/experiment66_protocol.py](source_packages/experiment66_intermediate_roots_fix1/experiment66_protocol.py)

### Exp67

- **Zenodo**　`experiment67_model_candidates_results.zip`
- **Summary**　`artifacts/v67/model_candidates/analysis/summary.json` → [Exp67.json](review/Exp67.json)
- **Record**　`artifacts/v67/model_candidates/execution/rows/bfs_prover_v2_7b/exp65__strict_frame__78a37a6161188714f480.c0.json`
- **Record**　`artifacts/v67/model_candidates/execution/rows/bfs_prover_v2_7b/exp65__strict_frame__78a37a6161188714f480.c1.json`
- **Record**　`artifacts/v67/model_candidates/analysis/root_table.jsonl`
- **Record**　`artifacts/v67/model_candidates/audit/audit.json`
- **Code**　[source_packages/experiment67_model_candidates/analyze_exp67.py](source_packages/experiment67_model_candidates/analyze_exp67.py)
- **Code**　[source_packages/experiment67_model_candidates/experiment67_protocol.py](source_packages/experiment67_model_candidates/experiment67_protocol.py)

### Exp69

- **Zenodo**　`experiment69_key_continuation_fix1_results.zip`
- **Summary**　`artifacts/v69/key_continuation_fix1/analysis/formal/summary.json` → [Exp69.json](review/Exp69.json)
- **Record**　`artifacts/v69/key_continuation_fix1/analysis/formal/confirmation.jsonl`
- **Record**　`artifacts/v69/key_continuation_fix1/analysis/formal/pairs.jsonl`
- **Record**　`artifacts/v69/key_continuation_fix1/analysis/formal/violations.jsonl`
- **Code**　[source_packages/experiment69_key_continuation_fix1/analyze_exp69.py](source_packages/experiment69_key_continuation_fix1/analyze_exp69.py)
- **Code**　[source_packages/experiment69_key_continuation_fix1/experiment69_protocol.py](source_packages/experiment69_key_continuation_fix1/experiment69_protocol.py)
- **Code**　[source_packages/experiment69_key_continuation_fix1/Experiment69ContinuationWorker.lean](source_packages/experiment69_key_continuation_fix1/Experiment69ContinuationWorker.lean)

### Exp71

- **Zenodo**　`experiment71_fixed_list_search_results.zip`
- **Summary**　`artifacts/v71/fixed_list_search/formal/analysis/summary.json` → [Exp71.json](review/Exp71.json)
- **Record**　`artifacts/v71/fixed_list_search/formal/analysis/policy_metrics.csv`
- **Record**　`artifacts/v71/fixed_list_search/formal/analysis/key_comparison.jsonl`
- **Record**　`artifacts/v71/fixed_list_search/formal/analysis/paired_root_metrics.jsonl`
- **Code**　[source_packages/experiment71_fixed_list_search/analyze_exp71.py](source_packages/experiment71_fixed_list_search/analyze_exp71.py)
- **Code**　[source_packages/experiment71_fixed_list_search/experiment71_protocol.py](source_packages/experiment71_fixed_list_search/experiment71_protocol.py)
- **Code**　[source_packages/experiment70_structure_key_search/experiment70_repl_patch.py](source_packages/experiment70_structure_key_search/experiment70_repl_patch.py)

### Exp72

- **Zenodo**　`experiment72_reprover_best_first_r4_fix1_results.zip`
- **Summary**　`artifacts/v72/reprover_best_first_r4_fix1/formal/analysis/summary.json` → [Exp72.json](review/Exp72.json)
- **Record**　`artifacts/v72/reprover_best_first_r4_fix1/formal/analysis/policy_metrics.csv`
- **Record**　`artifacts/v72/reprover_best_first_r4_fix1/formal/analysis/paired_root_metrics.jsonl`
- **Code**　[source_packages/experiment72_reprover_best_first_r4_fix1/analyze_exp72.py](source_packages/experiment72_reprover_best_first_r4_fix1/analyze_exp72.py)
- **Code**　[source_packages/experiment72_reprover_best_first_r4_fix1/experiment72_protocol.py](source_packages/experiment72_reprover_best_first_r4_fix1/experiment72_protocol.py)

### Exp73

- **Zenodo**　`experiment73_strict_key_new_states_results.zip`
- **Summary**　`artifacts/v73/strict_key_new_states/analysis/formal/summary.json` → [Exp73.json](review/Exp73.json)
- **Record**　`artifacts/v73/strict_key_new_states/analysis/followups/summary.json`
- **Record**　`artifacts/v73/strict_key_new_states/analysis/followups/push1.jsonl`
- **Record**　`artifacts/v73/strict_key_new_states/analysis/followups/push2.jsonl`
- **Record**　`artifacts/v73/strict_key_new_states/analysis/followups/twostep.jsonl`
- **Record**　`artifacts/v73/strict_key_new_states/analysis/formal/confirmation.jsonl`
- **Record**　`artifacts/v73/strict_key_new_states/analysis/formal/failures.jsonl`
- **Record**　`artifacts/v73/strict_key_new_states/analysis/formal/pairs.jsonl`
- **Record**　`artifacts/v73/strict_key_new_states/audit/audit.json`
- **Record**　`artifacts/v73/strict_key_new_states/frame/formal/pairs.jsonl`
- **Record**　`artifacts/v73/strict_key_new_states/frame/formal/roots.jsonl`
- **Code**　[source_packages/experiment73_strict_key_new_states/analyze_exp73.py](source_packages/experiment73_strict_key_new_states/analyze_exp73.py)
- **Code**　[source_packages/experiment73_strict_key_new_states/experiment73_protocol.py](source_packages/experiment73_strict_key_new_states/experiment73_protocol.py)
- **Code**　[source_packages/experiment73_strict_key_new_states/Experiment69ContinuationWorker.lean](source_packages/experiment73_strict_key_new_states/Experiment69ContinuationWorker.lean)

### Exp74

- **Zenodo**　`experiment74_reprover_beam_candidates_fix1_results.zip`
- **Summary**　`artifacts/v74/reprover_beam_candidates_fix1/analysis/summary.json` → [Exp74.json](review/Exp74.json)
- **Record**　`artifacts/v74/reprover_beam_candidates_fix1/analysis/root_table.jsonl`
- **Record**　`artifacts/v74/reprover_beam_candidates_fix1/audit/audit.json`
- **Code**　[source_packages/experiment74_reprover_beam_candidates_fix1/analyze_exp74.py](source_packages/experiment74_reprover_beam_candidates_fix1/analyze_exp74.py)
- **Code**　[source_packages/experiment74_reprover_beam_candidates_fix1/experiment74_protocol.py](source_packages/experiment74_reprover_beam_candidates_fix1/experiment74_protocol.py)

## Additional analyses

Use the following files in the code snapshot. The three companion checks are also described in [REPRODUCTION.md](review/REPRODUCTION.md).

| Result | Script in the code snapshot |
|---|---|
| Table 1 | [exp69_clustered_posthoc.py](posthoc/exp69_clustered_posthoc.py) |
| Table S5 | [exp69_posthoc_classification.py](posthoc/exp69_posthoc_classification.py) |
| Table S8 | [random_lists_posthoc.py](posthoc/random_lists_posthoc.py) |
| Tables 2–3, S9–S10 | [posthoc_stricter_frequency.py](posthoc/posthoc_stricter_frequency.py) |
| Table S12 | [posthoc_neural_procedure.py](posthoc/posthoc_neural_procedure.py) |


**Rebuilding model inputs.** See [the corrected input instructions](review/REPRODUCTION.md) for the 958 formal and 20 pilot states and the limits of historical replay.
