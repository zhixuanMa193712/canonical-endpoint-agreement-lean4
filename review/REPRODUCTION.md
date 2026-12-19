# Reproducing the checks

For a quick check, extract only Replication_Guide_v1.23.0.zip and open REVIEWER_GUIDE.html or REVIEWER_GUIDE.md. The formalization/ directory in the guide is self-contained. For the three companion analyses, see step 3 for the individual inputs. Use the full download for end-to-end checksum verification.

## 1. Verify the release

Use the complete dataset version, including its inherited files. Set DATA to the directory containing the downloaded ZIPs, README and release manifest. Set WORK to a fresh directory outside DATA. Replace the two paths below. Run each block in the same shell. On Linux, sha256sum -c can replace shasum -a 256 -c.

    export DATA="/path/to/zenodo-files"
    export WORK="/path/to/empty-working-directory"
    mkdir -p "$WORK"
    (cd "$DATA" && shasum -a 256 -c SHA256SUMS_v1.23.0.txt)
    unzip -q "$DATA/Replication_Guide_v1.23.0.zip" -d "$WORK/guide"
    unzip -q "$DATA/GitHub_release_v1.23.0.zip" -d "$WORK/code"
    (cd "$WORK/guide" && shasum -a 256 -c SHA256SUMS)
    (cd "$WORK/code" && shasum -a 256 -c SHA256SUMS.txt)

The outer manifest covers every dataset file except itself. The inner guide manifest covers only the guide. Keep original archives intact. Each study export also contains its own manifest. Use the corrected exports listed in archive_index.csv. The current supplement is also in code/docs/online_resource_1/. The current crosswalk is in README.md.

## 2. Check the formal proofs

With Lean 4.27.0 and Lake available, run the following from the extracted source tree. If using only the guide, run sh verify.sh in its formalization/ directory instead.

    (cd "$WORK/code/formalization" && sh verify.sh)

The script checks ten modules, treats warnings as errors and scans for explicit axiom declarations and proof placeholders. Inspect the axioms reported for the principal results. The build log is in evidence/Lean_verification_20261218.log. The same log accompanies the code in formalization/Verification.log.

| Result | Module |
|---|---|
| Theorem 1, including theorem1_paper | Theorem1.lean |
| Corollary 1 | Corollary.lean |
| Theorem 2 and Proposition 1 | Weaker.lean |
| Ancestor checks and representative selection | Ancestor.lean and AncestorChoice.lean |
| Finer-key counterexample in Section S8.1 | AncestorChecks.lean |
| Theorem 3 and Example 2 | SuccessorClasses.lean |
| Representative counterexamples in Section S8.2 | RepresentativeExamples.lean |
| Additional model checks | Checks.lean and ExtraChecks.lean |

The shortest-proof argument in Section S8.3 is a separate written argument. The assumptions concern the abstract model. These proofs do not establish safety for the recorded empirical keys.

## 3. Recompute the three companion results

Python 3.9 or later suffices. Keep assertions enabled. Each command reads archived data and writes a new output in the working directory. These checks invoke neither Lean nor a neural model.

    cd "$WORK/guide/analysis"
    python3 exp73_source_sensitivity.py "$DATA/experiment73_strict_key_new_states_results.zip" > "$WORK/exp73_source_sensitivity.json"
    python3 search_checks.py "$DATA" > "$WORK/search_checks.json"
    python3 table_s17.py > "$WORK/table_s17.json"
    for name in exp73_source_sensitivity search_checks table_s17
    do
        python3 -c 'import json,sys; a,b=[json.load(open(p)) for p in sys.argv[1:]]; sys.exit(0 if a==b else 1)' "$name.json" "$WORK/$name.json" || exit 1
    done

- Exp73 verifies two input hashes, 603 states from 393 theorems, seven failing states, the Wilson upper bound and the two bootstrap endpoints.
- The search check reconstructs Exp71 representative choices, checks the 83 eligible proof comparisons for each stricter policy, and checks 631 complete pairs in Exp72.
- The historical table_s17.py script checks current Table S12 using the archived neural analysis summary. It distinguishes D divided by all pairs from D divided by D plus E. Reconstructing that summary from the raw archives requires the frequency analysis below.

## 4. Recompute the archived post hoc analyses

From the code snapshot use the original wrapper with Python 3.12 and a separate empty output directory. The pairs step can extract more than 200,000 files. See the bundled posthoc/README.md for individual groups.

    cd "$WORK/code"
    python3.12 -B posthoc/reproduce.py "$DATA" "$WORK/posthoc-results"

| Wrapper group | Scripts and interpretation |
|---|---|
| pairs | exp69_posthoc_classification.py reproduces Table S5 and the weighted rates in S4.2. exp69_clustered_posthoc.py supplies the counts and clustered intervals of main Table 1. |
| random | random_lists_posthoc.py reads Exp65 fix1 for Table S8. |
| frequency | reduce_rows_posthoc.py processes Exp65 fix1, Exp66 fix1, Exp67 and Exp74 fix1. posthoc_stricter_frequency.py computes the stricter frequencies. posthoc_neural_procedure.py reconstructs the neural grouping analysis in S5.4 and Table S12. |

The wrapper compares parsed outputs against archived references. The random-list analysis allows absolute error up to 1e-12 for floating-point values.

### 4.1 Rebuild the model inputs with the corrected exports

From the extracted code snapshot, use Python 3.12 and the folder containing the Exp65 fix1, Exp66 fix1 and Exp67 result ZIPs.

    python3.12 -B corrected_inputs.py "$DATA" --output "$WORK/verified-inputs"

Choose a new output directory. The script checks the three archive hashes and the Exp65 repository counts used by the checkout readers for Exp66, Exp67, Exp73 and Exp74. It then runs the original Exp67 input builder using the corrected archives. The 958 formal states come from Exp65 (608) and Exp66 (350). Four of the 20 pilot texts are absent from the Exp66 fix1 content store. The script reads these texts from Exp67 inputs/pilot.jsonl and checks them against the Exp66 qualification hashes. Finally it compares both rebuilt JSONL files byte for byte with the archived inputs. This check does not regenerate neural proposals.

To check local project checkouts on a prepared machine, use the same script with the study number 66, 67, 73 or 74. For example, set EXP65_ROOT to the working Exp65 fix1 root with a valid local environment/checkout_map.json and EXP73_ROOT to a working copy for Exp73.

    python3.12 -B corrected_inputs.py "$DATA" --checkouts 73 --exp65-root "$EXP65_ROOT" --artifact-root "$EXP73_ROOT"

The original source packages and receipts preserve the paths and hashes used during execution. Use this adapter for the steps above. The first Exp65 and Exp66 runs are omitted. Rebuilding a correction from its predecessor or rerunning the full historical difference comparison requires those earlier runs. The original comparison reports, the Exp66 exception and both success criteria remain available in the corrected exports.

## 5. Inspect the study audits and original execution

Extract the selected result archives separately, check their manifests and follow each export's entry points for analysis and audit. Set the artifact root to the extracted results. Exp71 reads Exp68 for its tactic lists, Exp72 excludes the Exp62 pool, both use the Exp70 extension, and Exp74 uses Exp67. Use the fix1 packages for Exp72 and Exp74 so that copy receipts are checked. Earlier analyses use the instructions supplied with version 1.22.5.

Expect exit code 2 from the archived Exp66 fix1 audit. Confirm that only fix1_only_expected_differences failed. Any other failure needs separate investigation. The Exp72 audit uses recorded counts for 21 searches that could not be replayed in full. See AUDIT.md.

A fresh execution needs the frozen commits, toolchains, samples and seeds. See EXPERIMENTS.md for the two environments and exact generator revisions. Model weights are not distributed. Fresh outputs should be compared with the archives in a separate location. The offline checks above do not regenerate tactics.

### 5.1 Rerun the two corrected audits

Use fresh copies because the audit programs write reports. The following commands assume the code snapshot is in the working directory as in step 1.

    cd "$WORK/code"
    unzip -q "$DATA/experiment65_strict_reexecution_fix1_results.zip" -d "$WORK/a65"
    unzip -q "$DATA/experiment66_intermediate_roots_fix1_results.zip" -d "$WORK/a66"
    python3.12 -B source_packages/experiment65_strict_reexecution_fix1/audit_exp65.py --artifact-root "$WORK/a65/artifacts/v65/strict_reexecution_fix1"
    python3.12 -B source_packages/experiment66_intermediate_roots_fix1/audit_exp66.py --artifact-root "$WORK/a66/artifacts/v66/intermediate_roots_fix1" --exp65-results "$DATA/experiment65_strict_reexecution_fix1_results.zip"

Exp65 passes all ten checks. Exp66 exits with status 2 as described above. These commands verify the archived comparison reports and recompute primary counts. They do not repeat the comparison against the omitted first runs.
