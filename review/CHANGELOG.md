# Study design and execution history

The article reports the final protocols. This record identifies observations that were already available when later choices were made. Plans were written before the relevant runs unless the analysis is identified as post hoc. The plans were not publicly preregistered.

## Decisions and prior observations

| Choice | Available evidence | Treatment |
| --- | --- | --- |
| Structure comparison defined in Exp49 | Outcomes of the 4-project sample under text comparison | The rule was frozen before applying it to other projects. Results for both keys are available. |
| Grouping by procedure | Pair counts of the earlier study | Defined post hoc in the earlier study, then prespecified in Exp65, as explained in main Section 4.1 |
| The list of 18 tactics | Outcomes of the 4-project sample, in which `aesop` and `aesop?` formed the most frequent pair | The shorter list was fixed before the sensitivity analysis. See Section S5.1. |
| The 32-project sample | An earlier sample of 12 projects missed its precision criterion, and three recruitment attempts fell short | Reported as a descriptive sample without a decision threshold |
| The strict success criterion | The finding that `exact?` cited the theorem being proved | The two criteria are compared in Section S2.2 and success_counts.csv. |
| Structure with names, tested in Exp69 | The comparison had been proposed in our earlier study | Tested as a prespecified secondary comparison |
| Classification of failures as idle steps or differences in numbering | All failures of Exp69 | Labeled post hoc and reported after the prespecified rates (main Section 3.3, Section S4) |
| Rates weighted by the number of pairs of each kind | All failures of Exp69 | Labeled post hoc (Section S4.2) |
| Intervals for pairs that resample projects and states | All failures of Exp69 | Post hoc clustered intervals appear in main Table 1. Section S4.2 gives the Wilson intervals for the single-key match groups. |
| Exp73, the evaluation on new states | The classification of the failures of Exp69, in which every failure of pairs equal under both comparisons was a difference in numbering | The corrected normalization, the decision rule, and the tests beyond one step were frozen before its tactics ran (main Section 3.4, Section S4.3) |
| Clustering of source states by theorem and project in Exp73 | All Exp73 results, including the prespecified decision | Post hoc sensitivity analysis. The original one-sided Wilson rule remains in force (Section S4.3) |
| Exp74, beam search | The outcomes of Exp67 under sampling | Frozen before the beams were generated, and reported at the same states as Exp67 (Section S5.3) |
| Human-written steps added to every node of the breadth-first search | An inconclusive search benchmark of depth two and a study of hard theorems in which no theorem was solved | The breadth-first search tests which children to keep, not how to generate tactics (main Section 5.1). Exp72 uses no human-written step |
| The 29 qualified theorems not searched in Exp62 | The outcomes of an earlier search on the other 64 theorems | The two sets are reported separately (Section S6.2) |
| The design of Exp71, omitting three earlier variants and with the stricter comparison for human-written steps and ancestors | The outcomes of the earlier breadth-first searches Exp62, Exp68, and Exp70, in which near copies produced most of the saving | Frozen before its searches. The earlier searches are not reported (Section S6.2) |
| Order and ancestor checks in the 38 groups where Exp71 changed the representative | All Exp71 search records | Post hoc reconstruction of the two choices at each recorded parent in the variant (Section S6.2) |
| The budget and the number of theorems of Exp72 | Two pilots on 8 theorems, which solved 2 theorems and 1 with a proof of two or more steps | Fixed in revision 4 before its formal stage (Section S6.3) |
| Two supplementary analyses of Exp72 | The outcomes of 187 of its 640 theorems, including searches that did not run to their end | Labeled post hoc and reported beside the frozen decision, which stands (Section S6.3) |
| Rates of duplicates under the stricter comparison for the fixed list and for sampled proposals | All results of Exp65 fix1, Exp66 fix1, Exp67, and Exp69 fix1 | Computed from the archived keys without running any tactic, labeled post hoc in main Section 4 and Section S5.1. Exp74 included this comparison in advance |
| Sources of duplicates among the proposals of neural provers, by shared names in the arguments | All results of Exp67 and Exp74, including the prespecified split of duplicate pairs by group | Uses the grouping fixed in Exp67 and Exp74, with the program and a rule for the abstract hashed before the run, and labeled post hoc (main Section 4.3, Section S5.4) |
| Head labels recomputed in the earlier external runs | An escaping defect found after their outcomes | The article does not use affected counts. See the execution history below. |

## Corrections by study

The suffix `fix1` denotes a corrected study root. Exp65 and Exp66 were repeated. Exp69 used the corrected executor for the main study. Exp72 and Exp74 were reprocessed from copied records with their receipts checked. The correction process preserved the frozen samples and tactics.

| Study | Defect | Observed effect | Correction |
| --- | --- | --- | --- |
| Exp65, Exp66 | The kernel check rejected some valid proofs that close the goal (see below) | Strict successes of closing branches were undercounted | Second version of the check, runs repeated as `fix1` |
| Exp69 | Between next tactics the worker restored the member state with Lean's `saveState` and `restore`, which do not restore the counter that names auxiliary declarations, so the numbering of auxiliary lemmas depended on the next tactics run before | In the pilot, 2 of 5,434 next tactics gave different results in forward and reverse order, and the pilot failed its gate. The main run never used the first program | The second version restores the complete Core and Meta state before every next tactic |
| Exp74 | The analysis read the initial state from every execution row, but a row written after a failed Lean process has none | The analysis stopped with an error and wrote nothing | The analysis reads the field only where a row has it. Such rows were already excluded under both criteria, so no admitted state changed |
| Exp72 | The replay of the audit called a search that stopped because Lean failed during a tactic an unexpected result, and its recount of the totals left out the searches that cannot be replayed | Two checks of the audit failed, for 5 and 3 searches | The replay accepts such a failure as the last step of a search that stopped for it, and the recount adds the counts of the other searches from their records |

For the two execution defects, the affected runs were repeated in full. For the two others, no tactic ran again. A program copies the first root, except its analysis and audit, into the new root and records every copied file with its SHA-256. Before it reads anything, the corrected program checks that every file that generated, froze, or ran anything is byte for byte the frozen one, and that every copied file is unchanged. The analysis and the audit then run again on the new root.

Exp65 to Exp67 and Exp74 are not affected by the defect of Exp69, because each of their branches builds a fresh Core state from the information tree. The corrected analysis of Exp72 also reports the two supplementary analyses of Section S6.3 beside the frozen decision.

**A defect in the first version of the kernel check.** The first version of the strict program rejected some valid proofs that close the goal. Its kernel check failed in three situations. The first was a declaration in the local context whose value mentioned an assigned metavariable, such as a `let` or a `have` with a type. The second was a universe metavariable in the context or the goal, as for implicit arguments bound automatically in a theorem's header. The third was a goal that was data, such as a `Decidable` instance. The second version first instantiates assigned metavariables, replaces universe metavariables in the declaration's type by universe parameters as the elaborator does, and checks data goals as opaque definitions. Metavariables that occur only in the proof are still rejected. Exp65 and Exp66 were repeated in full with the second version (the correction log in AUDIT.md).

**Escaping errors in the records of the earlier external runs.** The programs of the earlier runs on external projects (Exp51, Exp53, and Exp64) wrote two regular expressions with one backslash too many. In the pattern that extracts the name of a tactic, this gave `simp`, `simpa`, `simp_all`, and `solve_by_elim` an empty name and both forms of Aesop the name `ae`, and release v1.21 corrected the archived counts. In the text normalization, it left generated identifiers in place and replaced every `t` by a space in the stored text records. No count of the article comes from these records. Exp65 ran the 32-project sample again with the correct patterns, and Table S8 uses its records.

## Breadth-first comparison with earlier designs

| Design choice | Exp68 and Exp70 | Exp71 |
| --- | --- | --- |
| Generic tactics | 24, with three near copies | 21, omitting those three variants |
| Next human-written step recognized by | text key | stricter comparison |
| Child rejected when equal to an ancestor under | text key | stricter comparison |
| Policies | 6 | 7, adding the variant of pruning by text |
| After a tactic timeout | the same session goes on | a new session, and the path is replayed |

**Timeouts.** LeanDojo does not resynchronize with Lean after a tactic exceeds its time limit. In version 4.20.0, `Dojo.run_tac` in `lean_dojo/interaction/dojo.py` reports the timeout. The next request is then sent while Lean may still be working on the earlier one, so a later answer can be read as the answer to another tactic. In the earlier searches Exp68 and Exp70, this produced proofs that did not compile. After a timeout, Exp71 and Exp72 therefore close the session and open a new one. They check that its initial state has the keys recorded for the theorem, and they replay the path of the current node before they run the next tactic. Replayed tactics do not count toward the limit on tactic calls, and reopening and replaying do not count toward the time limit. Both are recorded. A search stops after 12 new sessions. Three operational failures can also prevent a search from finishing. The first session may not reproduce the recorded keys of the initial state, a replay may not reproduce a state of the path, or Lean may fail during a tactic.

**Pilot.** The pilot ran the seven policies on the 4 pilot theorems. Every policy solved 3 of them with 941 tactic calls, every search ran to its end, and the pilot passed its gate.

## Best-first pilots and protocol amendments

**Revisions before the formal stage.** The first two pilots ran on the same 8 theorems. With 1,024 calls and 300 seconds, and then with 2,048 calls and 600 seconds, every policy solved the same 2 theorems, one of them with a proof of two or more steps. At this rate, 400 formal theorems would likely give fewer than the 60 such proofs that the decision needs. Doubling the budget had not helped, so the third revision kept 1,024 calls and planned 800 theorems. Its selection of theorems then left only 682 candidates (Section S1.2), and the fourth revision took 640 formal theorems and kept the time limit of 600 seconds, to make the call limit more likely to bind. Its pilot, on the 8 pilot theorems of Section S1.2, again solved 2 theorems under every policy, one with a proof of two or more steps, and passed its checks. The records of the first two pilots are not part of the archive.

**Supplementary analyses.** The rule did not anticipate failures that all policies share, which count against the pruned search. We noticed this after 187 of the 640 theorems had been searched and wrote two supplementary analyses into the plan on 23 November 2026, before the remaining theorems were searched. They are post hoc. The first leaves out the seven theorems at which all three policies stopped in the same way before they could differ, namely the first six of the list and `cfc_nonpos`. It counts 3 losses among 243 theorems, with an upper bound of 3.0%. The second counts a loss only at a theorem that full expansion solved after running to its end, and it counts 1 loss among 241, with an upper bound of 1.8%. Under either analysis, all four conditions hold, also with the solves reported by the search. We report them next to the decision, which they do not replace.

The first Exp69 pilot and the first two Exp72 pilot revisions were not exported. A pilot description is not a claim that its raw records are included. Exp68 and Exp70 supply inputs only. The current primary coverage decision remains unchanged.
