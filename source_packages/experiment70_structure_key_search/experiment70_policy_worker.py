"""Execute one frozen Exp70 search policy in one fresh LeanDojo session.

The search loop is that of experiment62_policy_worker.py and
experiment68_policy_worker.py: breadth first, the candidate panel at every
expanded node with the registered next witness step at rank four, children
kept by the policy, a child whose text key is an ancestor's rejected, stop at
the first proof or a budget. What is new is the key a policy prunes with.

Every new state has three keys: the text key of Exp62 and Exp68, the structure
key returned by the Exp70 REPL, and the both key (equal text and equal
structure). A sibling policy keeps the first child of each key among the
children of one node. A global policy keeps a child only if its key was never
kept anywhere in this search, the root included. A state whose structure key
could not be computed gets a structure key of its own, so that it is never
merged under the structure or the both key.

The receipt records every executed tactic with the three keys of its result,
and, per search, the duplicates under each key and how often a text group held
several structure keys or a structure group several text keys.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from experiment70_protocol import (
    GLOBAL_POLICIES, JOB_SCHEMA, KEYS, MIN_WITNESS_DEPTH, POLICY_KEY, PROTOCOL_VERSION, VERSION, atomic_json_dump,
    child_keys, choose_children, json_sha256, key_groups, ordered_candidates, read_json, seal, split_groups,
    tactic_head,
)
from experiment70_dojo import (
    canonical_repo, lean_pid, load_lean_dojo, open_dojo, run_tactic, state_result, theorem_for, use_repl,
)


@dataclass
class SearchNode:
    state_obj: Any
    keys: dict[str, str]
    path: list[str]
    ancestor_text_keys: frozenset[str]


def run_search(inp: dict[str, Any], output: Path) -> dict[str, Any]:
    if output.exists():
        raise FileExistsError("Exp70 policy receipt overwrite is forbidden")
    job, target = inp["job"], inp["target"]
    if (inp.get("input_identity_sha256") != json_sha256({k: v for k, v in inp.items() if k != "input_identity_sha256"})
            or job.get("job_identity_sha256") != json_sha256({k: v for k, v in job.items() if k != "job_identity_sha256"})
            or job.get("target_id") != target.get("target_id")
            or job.get("candidate_panel_sha256") != target.get("candidate_panel_sha256")
            or job.get("pruning_key") != POLICY_KEY.get(job.get("policy"))):
        raise ValueError("Exp70 policy worker input changed")
    policy = job["policy"]
    kind = POLICY_KEY.get(policy)
    started = time.monotonic()
    value: dict[str, Any] = {
        "schema": JOB_SCHEMA, "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": job["stage"],
        "job": job, "job_id": job["job_id"], "target_id": target["target_id"], "theorem_id": target["theorem_id"],
        "set": target["set"], "stratum": target["stratum"], "policy": policy, "pruning_key": kind,
        "input_identity_sha256": inp["input_identity_sha256"], "worker_pid": os.getpid(), "attempt_ordinal": 1,
        "retry_permitted": False, "witness_injection_disclosed": True, "scientific_retry_count": 0,
        "manual_reconciliation_count": 0,
    }
    context = None
    search_started = initialization_finished = search_finished = proof_elapsed = None
    counters = {
        "expanded_nodes": 0, "tactic_invocations": 0, "successful_nonterminal_transitions": 0,
        "lean_rejections": 0, "tactic_timeouts": 0, "selected_children": 0, "cycle_children_rejected": 0,
        "witness_injections": 0, "maximum_queue_size": 1,
        # children that repeat an earlier sibling, under each key
        "sibling_duplicates_text": 0, "sibling_duplicates_struct": 0, "sibling_duplicates_both": 0,
        # sibling groups of one key that hold several values of the other key
        "text_groups_split_by_structure": 0, "structure_groups_split_by_text": 0,
        # what the policy discarded as duplicates, and how many of those differed in the other key
        "dropped_children": 0, "dropped_children_differing_in_other_key": 0, "global_duplicates_dropped": 0,
        "struct_key_unavailable": 0, "structure_nodes_visited": 0,
    }
    observed: dict[str, set[str]] = {k: set() for k in KEYS}
    # keys kept anywhere in the search, and the keys of the node kept for each of them
    kept: dict[str, dict[str, dict[str, str]]] = {k: {} for k in KEYS}
    transition_rows: list[dict[str, Any]] = []
    solved, proof, operational_failure, budget_exhausted = False, None, False, False
    stop_reason = "queue_exhausted"

    def keys_of(result: dict[str, Any]) -> dict[str, str]:
        struct = result.get("struct_key")
        if struct is None:
            struct = f"unavailable:{counters['struct_key_unavailable']}"
            counters["struct_key_unavailable"] += 1
        counters["structure_nodes_visited"] += int(result.get("struct_visited") or 0)
        return child_keys(str(result["text_key"]), str(struct))

    def remember(keys: dict[str, str]) -> None:
        for k in KEYS:
            kept[k].setdefault(keys[k], keys)

    try:
        api = load_lean_dojo()
        value["lean_path_library"] = use_repl(inp["artifact_root"])
        repo = canonical_repo(api)
        theorem = theorem_for(api, repo, target)
        context = open_dojo(api, theorem, job["tactic_timeout_seconds"])
        dojo, initial = context.__enter__()
        initial_result = state_result(dojo, initial)
        if initial_result["text_key"] != target["live_initial_endpoint_key"]:
            raise ValueError("Exp70 live initial text key differs from the one recorded for the root")
        initial_keys = keys_of(initial_result)
        initialization_finished = search_started = time.monotonic()
        queue: collections.deque[SearchNode] = collections.deque(
            [SearchNode(initial, initial_keys, [], frozenset({initial_keys["text"]}))])
        for k in KEYS:
            observed[k].add(initial_keys[k])
        remember(initial_keys)
        while queue:
            if time.monotonic() - search_started >= job["policy_timeout_seconds"]:
                stop_reason, budget_exhausted = "policy_timeout", True
                break
            if counters["expanded_nodes"] >= job["maximum_expanded_nodes"]:
                stop_reason, budget_exhausted = "maximum_expanded_nodes", True
                break
            node = queue.popleft()
            if len(node.path) >= job["maximum_search_depth"]:
                continue
            counters["expanded_nodes"] += 1
            next_witness = target["live_witness_next_tactic_by_endpoint"].get(node.keys["text"])
            if next_witness is not None:
                counters["witness_injections"] += 1
            candidates = ordered_candidates(target["candidate_panel"], next_witness)
            children: list[dict[str, Any]] = []
            runtime_states: dict[int, Any] = {}
            for candidate_position, tactic in enumerate(candidates):
                if counters["tactic_invocations"] >= job["maximum_tactic_invocations"]:
                    stop_reason, budget_exhausted = "maximum_tactic_invocations", True
                    break
                if time.monotonic() - search_started >= job["policy_timeout_seconds"]:
                    stop_reason, budget_exhausted = "policy_timeout", True
                    break
                counters["tactic_invocations"] += 1
                result = run_tactic(api, dojo, node.state_obj, tactic)
                row = {
                    "expanded_node_ordinal": counters["expanded_nodes"], "parent_depth": len(node.path),
                    "parent_endpoint_key": node.keys["text"], "parent_struct_key": node.keys["struct"],
                    "candidate_position_executed": candidate_position,
                    "tactic": tactic, "head": tactic_head(tactic), "registered_next_witness": tactic == next_witness,
                    "kind": result["kind"], "terminal": result.get("terminal") is True,
                    "endpoint_key": None, "struct_key": None, "both_key": None,
                    "state_sha256": result.get("state_sha256"), "struct_visited": result.get("struct_visited"),
                    "struct_error_sha256": result.get("struct_error_sha256"),
                    "elapsed_seconds_descriptive": result.get("elapsed_seconds_descriptive"),
                }
                transition_rows.append(row)
                if result["kind"] == "proof_finished":
                    solved, proof = True, node.path + [tactic]
                    proof_elapsed = time.monotonic() - search_started
                    stop_reason = "proved"
                    break
                if result["kind"] == "tactic_state":
                    counters["successful_nonterminal_transitions"] += 1
                    keys = keys_of(result)
                    row.update({"endpoint_key": keys["text"], "struct_key": keys["struct"], "both_key": keys["both"]})
                    for k in KEYS:
                        observed[k].add(keys[k])
                    runtime_states[len(children)] = result["state_obj"]
                    children.append({"child_index": len(children), "tactic": tactic, "head": tactic_head(tactic),
                                     "keys": keys, "state_text_sha256": result["state_sha256"]})
                elif result["kind"] == "lean_rejection":
                    counters["lean_rejections"] += 1
                elif result["kind"] == "tactic_timeout":
                    counters["tactic_timeouts"] += 1
                else:
                    operational_failure, stop_reason = True, "operational_failure_during_tactic"
                    value.update({"operational_error_kind": result["kind"],
                                  "operational_error_type": result.get("error_type"),
                                  "operational_error_sha256": result.get("error_sha256"),
                                  "operational_error_tail": result.get("error_tail")})
                    break
            if solved or operational_failure or budget_exhausted:
                break
            for k in KEYS:
                counters[f"sibling_duplicates_{k}"] += len(children) - len(key_groups(children, k))
            counters["text_groups_split_by_structure"] += split_groups(children, "text", "struct")
            counters["structure_groups_split_by_text"] += split_groups(children, "struct", "text")
            selected = choose_children(policy, children, set(kept[kind]) if policy in GLOBAL_POLICIES else None)
            if kind is not None:
                other = {"text": "struct", "struct": "text"}.get(kind)
                chosen = {int(child["child_index"]) for child in selected}
                local = {child["keys"][kind]: child["keys"] for child in selected}
                for child in children:
                    if int(child["child_index"]) in chosen:
                        continue
                    counters["dropped_children"] += 1
                    key = child["keys"][kind]
                    keeper = local.get(key) or kept[kind].get(key)
                    if other is not None and keeper is not None and keeper[other] != child["keys"][other]:
                        counters["dropped_children_differing_in_other_key"] += 1
                if policy in GLOBAL_POLICIES:
                    counters["global_duplicates_dropped"] += len(key_groups(children, kind)) - len(selected)
            counters["selected_children"] += len(selected)
            for child in selected:
                keys = child["keys"]
                if keys["text"] in node.ancestor_text_keys:
                    counters["cycle_children_rejected"] += 1
                    continue
                queue.append(SearchNode(state_obj=runtime_states[int(child["child_index"])], keys=keys,
                                        path=node.path + [str(child["tactic"])],
                                        ancestor_text_keys=node.ancestor_text_keys | {keys["text"]}))
                remember(keys)
            counters["maximum_queue_size"] = max(counters["maximum_queue_size"], len(queue))
        value.update({"lean_process_pid": lean_pid(dojo), "initial_endpoint_key": initial_keys["text"],
                      "initial_struct_key": initial_keys["struct"], "initial_both_key": initial_keys["both"]})
    except Exception as error:
        operational_failure, stop_reason = True, "dojo_initialization_or_worker_exception"
        value.update({"operational_error_type": type(error).__name__,
                      "operational_error_sha256": json_sha256(str(error)),
                      "operational_error_tail": str(error)[-4000:]})
    finally:
        if search_started is not None:
            search_finished = time.monotonic()
        if context is not None:
            try:
                context.__exit__(None, None, None)
            except Exception:
                pass
    elapsed = time.monotonic() - started
    value.update(counters)
    value.update({
        "solved": solved, "proof": proof, "proof_length": len(proof) if proof is not None else None,
        "multi_step_solved": proof is not None and len(proof) >= MIN_WITNESS_DEPTH,
        "time_to_first_proof_seconds_descriptive": proof_elapsed,
        "search_wall_clock_seconds_descriptive": (search_finished - search_started
                                                  if search_started is not None and search_finished is not None
                                                  else None),
        "environment_initialization_seconds_descriptive": (initialization_finished - started
                                                           if initialization_finished is not None else None),
        "wall_clock_seconds_descriptive": elapsed, "budget_exhausted": budget_exhausted,
        "operational_failure": operational_failure, "coverage_evaluable": not operational_failure,
        "efficiency_evaluable": not operational_failure, "stop_reason": stop_reason,
        "unique_observed_endpoint_keys": sorted(observed["text"]),
        "unique_observed_endpoint_count": len(observed["text"]),
        "unique_observed_structure_count": len(observed["struct"]),
        "unique_observed_both_count": len(observed["both"]),
        "transition_rows": transition_rows,
        "all_tactic_invocations_actual": len(transition_rows) == counters["tactic_invocations"],
        "fresh_policy_worker_process": True, "fresh_lean_session_process": value.get("lean_process_pid") is not None,
    })
    atomic_json_dump(seal(value), output)
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    row = run_search(read_json(args.input), Path(args.output).resolve())
    print(json.dumps({k: row[k] for k in ("policy", "solved", "proof_length", "tactic_invocations", "stop_reason")}))
