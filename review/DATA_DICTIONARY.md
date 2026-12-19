# Reading the archived records

The exports preserve the original field names. In particular, a strict **success criterion** governs individual tactic executions. A **stricter comparison** requires agreement of the text and structure keys. The two terms have separate meanings.

| Archive label | Meaning in the article |
| --- | --- |
| root | sampled state, the proof state recovered before a human-written tactic, or the theorem of a search |
| authored tactic, authored replay, witness | human-written step, the replay check of main Section 3.1 |
| endpoint | resulting state of a tactic |
| $κ_text$, `text48`, `text69`, textual record | text comparison with the normalization of main Section 3.1 |
| `text` (Exp73) | text comparison with the corrected normalization of main Section 3.4 |
| $κ_struct$, `exp49-strict-goal-structure-v1`, structural record | structure comparison |
| `both`, `strict` (Exp73) | the stricter comparison, equal text and equal structure |
| `root_id`, `start_id` (Exp73) | Identifier of a sampled state and link from a later step to its initial record. The latter groups states by theorem in the sensitivity analysis. |
| `class`, `complete` (Exp73) | The pair's input match category and whether its test completed. The source-state analysis uses complete pairs of class `strict`. |
| named key, `named` | structure with names, the comparison proposed in our earlier study |
| positive root | sampled state with a duplicate pair, counting pairs that close the goal |
| nonterminal positive root | sampled state with duplicates, as counted in the article |
| case series | 4-project sample |
| strict frame | 32-project sample |
| panel, candidate panel | candidate tactics, the fixed list of 23 tactics |
| `dedup`, `L-mechanism-diverse` | list of 18 tactics |
| implementation group | grouping by procedure |
| lenient criterion, archived rule | earlier success criterion, which requires only that no exception is raised |
| strict criterion, strict rule | strict success criterion of main Section 3.1 |
| arm `start`, arm `middle` | first steps, later steps |
| arm `other` | sampled states for which the position data do not mark the start of the proof, excluding the separately sampled later steps |
| continuation | next tactic |
| violation, `success_differs`, `result_differs` | failure of the safety condition, in which a next tactic succeeds on one state only or reaches successor states that the comparison distinguishes |
| `idle` | idle step (main Section 2.4, before Definition 3) |
| groups `programs`, `model`, `names` | next tactics from the fixed list, proposals of BFS-Prover-V2, name probes |
| `twostep`, `push1`, `push2` | the tests beyond one step of main Section 3.4 |
| `efficiency_complete` (policy suffix) | Both runs in the comparison completed. Exp72 uses these pairs for call savings. |
| `verified_loss` (policy suffix) | Loss under the coverage rule after recompilation. In Exp72 this flag also counts incomplete cases. |
| `full` (Exp71), `none` (Exp72) | full expansion |
| `sibling_text`, `sibling_struct`, `sibling_both` | duplicate pruning at each node by text, by structure, and by the stricter comparison |
| `sibling_text_divergent` | the variant of pruning by text of main Section 5.2 |
| `global_text`, `global_both`, and `text`, `both` (Exp72) | global duplicate detection by text and by the stricter comparison |
| merged child, dropped child | a successor node that a policy discards |
| structure key, `exp70-structure-v1` | hash of the record of structure comparison, returned by the extended search tool |
| REPL | the Lean program through which LeanDojo runs tactics and reads states, here called the interface between the search tool and Lean |
| operational failure, incomplete pair | a search that did not run to its end, and a pair of searches of which one did not |
| `exp62_confirmation`, `exp62_unused_qualified` | the 64 theorems of the earlier study and the 29 unused theorems of the breadth-first search |

## Counting units

- Exp69 counts a matching pair once per comparison, even when several subsequent tactics expose a violation. Match categories and comparison rows have different denominators.
- Exp73 uses 603 source states for the decision and 2,680 matching pairs for the descriptive pair rate. The 3,998 complete pairs also include single-key matches.
- Exp65–67 and Exp74 report unweighted project means unless the table specifies pooled pairs. For a state with zero qualifying proposals the duplicate indicator is zero and the duplicate share is undefined.
- Exp72 reports total solves over 640 theorems, savings over 631 complete pairs, and conservative loss coverage over 250 cases. One actual loss plus nine incomplete cases give ten losses under that rule.
