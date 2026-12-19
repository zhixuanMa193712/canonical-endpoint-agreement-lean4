# Validation and exceptions

A matching file checksum establishes file identity. Each study has a separate audit of study-specific assertions. The Exp66 fix1 audit contains a failed assertion.

## Exp66 fix1

**Audit exception in Exp66 `fix1`.** Of the 350 rows compared across runs, 282 matched, 67 differed only as expected from the kernel correction, and one had an unexpected difference. At state `strict_frame:67ec60342f5a68f10d74`, `aesop?` failed under both success criteria in both runs. Its nested `simp` call reached the 200,000-heartbeat limit. Under the earlier criterion, the diagnostic reported the timeout at `whnf` in the first run and at `isDefEq` in `fix1`. This changed the diagnostic from 300 to 303 bytes and changed its SHA-256 hash.

The comparison script allowed only changes associated with the kernel correction. The diagnostic difference fell outside that rule, so `fix1_only_expected_differences` failed. The audit required all 17 checks to pass and therefore recorded `audit_passed` as `false`. The other 16 checks passed, including the independent recount of the primary results. The diagnostic change did not alter the success classification of this call.

The expected audit exit status is 2. The archived report and its comparison rule are unchanged. Inspect `evidence/Exp66_diagnostic.json` for the checked fields and hashes.

## Independent reruns and replay limits

The independent implementation ran 23 tactics on 96 sampled states, giving 2,208 applications in each of six modes.

| Mode | Tactic order | Process scope | Result |
| --- | --- | --- | --- |
| M0 | original order | one per state | same content as the archived runs |
| M1 | reverse order | one per state | same as M0 |
| M2 | shuffled, seed 500052 | one per state | same as M0 |
| M3 | shuffled, seed 500053 | one per state | same as M0 |
| M4 | shuffled, seed 500054 | one per state | same as M0 |
| M5 | original order | one per tactic | same as M0 |

**Audit.** The audit replays every search from its executed tactics alone. It rebuilds the queue with its own statement of each policy. At every expanded node, it requires the recorded parent, the order of the tactics, and the three keys to be those that the replay expects. All 651 searches passed, and the audit recomputed every count of this section.

**Audit.** The audit does not use the code of the analysis or of the search. It replays each eligible search from its record and the proposal files with its own priority queue. At each step, the node expanded must be the one that the queue gives, and the tactics run must be the proposals of the node's text key in order. Every successor must be rejected, discarded, or added as the policy says. A new session may start only after a timeout. The replay covers 1,899 searches. The other 21, at the seven theorems whose initial state or path was not reproduced, could not be replayed in full, and their counts enter the recount from their records. The audit also checks every compiled file against its source and its stored output of Lean.

## Incomplete cases in Exp72

- At six theorems, the first session of every policy gave an initial state whose structure key differed from the one recorded at qualification, while its text key was the same. They are `Matroid.Base.inter_basis_iff_compl_inter_basis_dual`, `cfc_inv_id`, `newton_seq_dist`, `Set.ncard_le_one_iff`, `IsSelfAdjoint.neg_algebraMap_norm_le_self`, and `cfc_add`.
- At `cfc_nonpos`, Lean failed during the 50th tactic in all three policies.
- At `ProbabilityTheory.kernel.density_nonneg`, every policy stopped after a tactic timeout, because replaying the path in a new session gave a state other than the recorded one. Full expansion stopped after 522 calls and the two other policies after 266.
- At `Batteries.RBNode.lowerBound?_le'`, Lean failed during a tactic in both pruned searches after 979 calls. Full expansion reached its limit of 1,024 calls without a proof.

The only observed loss among complete pairs was `Filter.EventuallyLE.mul_le_mul'`, which full expansion solved after 649 calls and both pruned searches did not solve within 1,024. The stricter comparison gained `subsingleton_or_nontrivial`, `Real.mk_neg`, `Sum.lex_acc_inr`, `MeasureTheory.integrable_add_iff_integrable_left`, and `Finset.val_eq_singleton_iff`, all with 875 to 999 calls, at theorems where full expansion reached its limit of calls. Text comparison gained the same five theorems and `Real.mul_self_sqrt`.

In seven of the nine incomplete cases the three policies stopped identically before diverging. The additional analyses in CHANGELOG.md do not replace the prespecified rule. Eight of the nine pairs lacked an evaluable baseline result. In the remaining pair, full expansion exhausted its budget without finding a proof. The prespecified rule still counted all nine pairs as losses in addition to the single observed loss, giving 10/250 with a one-sided 95% Wilson upper bound of 6.6%. See Section S6.3 of Online Resource 1.
