# Duplicate-state pruning in automated proof search for Lean 4

This standalone project accompanies Section 2 and Appendix A of “Different Tactics, Same State: When Is Duplicate-State Pruning Safe in Automated Proof Search for Lean 4?” The corresponding supplementary material is in [Online Resource 1](../docs/online_resource_1/Online_Resource_1_Draft.pdf).

Use Lean 4.27.0 with Lake. In this directory, check the delivered files with `shasum -a 256 -c SHA256SUMS` and then run `sh verify.sh`. The script builds all ten modules and checks them individually with warnings treated as errors. Verification.log records a clean build.

## Theorem map

Names below are relative to FirstProof.

| Article | Lean entry points |
| --- | --- |
| Theorem 1 and A.2 | Theorem1.lean, theorem1_paper, theorem1_limits, Certified, Guarantee |
| Corollary 1 and A.3 | Corollary.lean, Representatives.corollary1 and corollary1_search |
| Theorem 2 and A.2 | Weaker.lean, IdleSafe, idle_transfer, theorem2 |
| Proposition 1 and A.2 | Weaker.lean, SoundKey, finer, behavior_transfer, proposition1 |
| A.3 and S8.1 | Ancestor.lean, AncestorChoice.lean, AncestorChecks.lean, including Ancestor.Tests.finer_counterexample |
| Theorem 3 and A.1 | SuccessorClasses.lean, SuccessorClasses.transfer_iff, theorem3 and theorem3_limits. The underlying simulation is Weak.conclusion in Weaker.lean. Ancestor.conclusion handles compatible ancestor checks. |
| Example 2 | SuccessorClasses.lean, separation and tinyWin. Tactics 0 and 1 correspond to false and true. |
| S8.2 | RepresentativeExamples.lean, idleExample, behaviorExample, idleNotPositional and positionalNotIdle |
| S7 | The printed axiom dependencies and example traces are recorded in Verification.log. |

S7 and S8 refer to Online Resource 1. The two additional modules state the set-based interface and check the separation examples. The proof by shortest remaining distance in S8.3 is explanatory and is not part of the mechanization. The formalization assumes an abstract deterministic model and does not verify the empirical keys, the Lean tactic engine, the Python implementation, or a wall-clock bound.
