"""Execute one frozen Exp71 search policy for one root, in fresh LeanDojo sessions.

The search loop is that of Exp62, Exp68 and Exp70 (breadth first, the panel of
the root at every expanded node, stop at the first proof or a budget), with the
changes of Exp71.

- The panel is the reduced one of the frame (no near copies).
- The next authored step is recognized by the both key of the node and moved
  to rank four.
- A child whose both key equals that of an ancestor is rejected, in every
  policy. A child whose text key equals an ancestor's while its both key does
  not is counted: Exp70 rejected such children.
- The policy decides which children are kept (experiment71_protocol.choose_children).
- After a tactic timeout the session is stale. Before the next tactic runs, a
  fresh session is opened, its initial state must have the root's keys, and the
  path of the node being expanded is replayed; every replayed state must have
  the keys recorded for it. Replayed tactics are not charged to the call budget
  and the time spent reopening and replaying is not charged to the policy
  clock; both are recorded. At most MAX_SESSION_RESTARTS sessions are reopened;
  after that the search stops (``session_restart_limit``).

The receipt records every executed tactic with the three keys of its result and
the session it ran in, the restarts, and per search the duplicates under each
key, the split groups, what the policy dropped, how many of the dropped
children differed in the other key, and how often sibling_text_divergent kept a
member other than the first.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from experiment71_dojo import Session, canonical_repo, load_lean_dojo, theorem_for, use_repl
from experiment71_protocol import (
    GLOBAL_POLICIES, JOB_SCHEMA, KEYS, MAX_SESSION_RESTARTS, MIN_WITNESS_DEPTH, POLICY_KEY, PROTOCOL_VERSION,
    VERSION, atomic_json_dump, child_keys, choose_children, json_sha256, key_groups, ordered_candidates, read_json,
    seal, split_groups, tactic_head,
)


class ReplayMismatch(RuntimeError):
    pass


class RestartLimit(RuntimeError):
    pass


@dataclass
class SearchNode:
    state_obj: Any
    generation: int
    keys: dict[str, str]
    path: list[str]
    path_keys: list[dict[str, str]]
    ancestor_both_keys: frozenset[str]
    ancestor_text_keys: frozenset[str] = field(default_factory=frozenset)


def run_search(inp: dict[str, Any], output: Path) -> dict[str, Any]:
    if output.exists():
        raise FileExistsError("Exp71 policy receipt overwrite is forbidden")
    job, target = inp["job"], inp["target"]
    if (inp.get("input_identity_sha256") != json_sha256({k: v for k, v in inp.items() if k != "input_identity_sha256"})
            or job.get("job_identity_sha256") != json_sha256({k: v for k, v in job.items() if k != "job_identity_sha256"})
            or job.get("target_id") != target.get("target_id")
            or job.get("candidate_panel_sha256") != target.get("candidate_panel_sha256")
            or job.get("candidate_panel_sha256") != json_sha256(target.get("candidate_panel"))
            or job.get("pruning_key") != POLICY_KEY.get(job.get("policy"))):
        raise ValueError("Exp71 policy worker input changed")
    policy = job["policy"]
    kind = POLICY_KEY.get(policy)
    witness_of: dict[str, str] = target["live_witness_next_tactic_by_both"]
    started = time.monotonic()
    value: dict[str, Any] = {
        "schema": JOB_SCHEMA, "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": job["stage"],
        "job": job, "job_id": job["job_id"], "target_id": target["target_id"], "theorem_id": target["theorem_id"],
        "set": target["set"], "stratum": target["stratum"], "policy": policy, "pruning_key": kind,
        "input_identity_sha256": inp["input_identity_sha256"], "worker_pid": os.getpid(), "attempt_ordinal": 1,
        "retry_permitted": False, "witness_injection_disclosed": True, "witness_recognized_by": "both",
        "ancestor_rejection_key": "both", "scientific_retry_count": 0, "manual_reconciliation_count": 0,
    }
    session: Session | None = None
    search_started = initialization_finished = search_finished = proof_elapsed = None
    paused = 0.0
    counters = {
        "expanded_nodes": 0, "tactic_invocations": 0, "successful_nonterminal_transitions": 0,
        "lean_rejections": 0, "tactic_timeouts": 0, "selected_children": 0, "cycle_children_rejected": 0,
        "children_text_equal_to_ancestor_with_other_structure": 0,
        "witness_injections": 0, "maximum_queue_size": 1,
        "sibling_duplicates_text": 0, "sibling_duplicates_struct": 0, "sibling_duplicates_both": 0,
        "text_groups_split_by_structure": 0, "structure_groups_split_by_text": 0,
        "dropped_children": 0, "dropped_children_differing_in_other_key": 0, "global_duplicates_dropped": 0,
        "divergent_choices": 0, "struct_key_unavailable": 0, "structure_nodes_visited": 0,
        "session_restarts": 0, "replayed_tactic_invocations": 0,
    }
    observed: dict[str, set[str]] = {k: set() for k in KEYS}
    kept: dict[str, dict[str, dict[str, str]]] = {k: {} for k in KEYS}
    transition_rows: list[dict[str, Any]] = []
    restart_events: list[dict[str, Any]] = []
    solved, proof, operational_failure, budget_exhausted = False, None, False, False
    stop_reason = "queue_exhausted"
    root_state: dict[str, Any] = {}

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

    def clock() -> float:
        return time.monotonic() - search_started - paused

    def same_keys(result: dict[str, Any], keys: dict[str, str]) -> bool:
        if result.get("kind", "tactic_state") != "tactic_state" or result["text_key"] != keys["text"]:
            return False
        if str(keys["struct"]).startswith("unavailable:"):
            return result.get("struct_key") is None
        return result.get("struct_key") == keys["struct"]

    def restart(reason: str) -> None:
        nonlocal paused
        if counters["session_restarts"] >= MAX_SESSION_RESTARTS:
            raise RestartLimit(reason)
        t0 = time.monotonic()
        counters["session_restarts"] += 1
        fresh = session.open()
        if not same_keys(fresh, initial_keys):
            raise ReplayMismatch("the initial state of a fresh session has other keys")
        root_state["obj"] = fresh["state_obj"]
        spent = time.monotonic() - t0
        paused += spent
        restart_events.append({"after_tactic_invocation": counters["tactic_invocations"], "reason": reason,
                               "generation": session.generation, "seconds": spent})

    def state_for(node: SearchNode) -> Any:
        """The state of a node in the current session, replaying its path if it came from an older one."""
        nonlocal paused
        if node.generation == session.generation:
            return node.state_obj
        t0 = time.monotonic()
        state = root_state["obj"]
        for tactic, keys in zip(node.path, node.path_keys):
            result = session.run(state, tactic)
            counters["replayed_tactic_invocations"] += 1
            if result["kind"] == "tactic_timeout":
                paused += time.monotonic() - t0
                restart("timeout_during_replay")
                return state_for(node)
            if not same_keys(result, keys):
                raise ReplayMismatch(f"replaying {tactic!r} gave another state than the search recorded")
            state = result["state_obj"]
        node.state_obj, node.generation = state, session.generation
        paused += time.monotonic() - t0
        restart_events[-1]["replayed_paths"] = restart_events[-1].get("replayed_paths", 0) + 1
        return state

    try:
        api = load_lean_dojo()
        value["lean_path_library"] = use_repl()
        repo = canonical_repo(api)
        session = Session(api, theorem_for(api, repo, target), job["tactic_timeout_seconds"])
        initial = session.open()
        if initial["text_key"] != target["live_initial_endpoint_key"]:
            raise ValueError("Exp71 live initial text key differs from the one recorded for the root")
        initial_keys = keys_of(initial)
        if initial_keys["struct"] != target["live_initial_struct_key"]:
            raise ValueError("Exp71 live initial structure key differs from the requalification")
        root_state["obj"] = initial["state_obj"]
        initialization_finished = search_started = time.monotonic()
        queue: collections.deque[SearchNode] = collections.deque([SearchNode(
            initial["state_obj"], session.generation, initial_keys, [], [], frozenset({initial_keys["both"]}),
            frozenset({initial_keys["text"]}))])
        for k in KEYS:
            observed[k].add(initial_keys[k])
        remember(initial_keys)
        while queue:
            if clock() >= job["policy_timeout_seconds"]:
                stop_reason, budget_exhausted = "policy_timeout", True
                break
            if counters["expanded_nodes"] >= job["maximum_expanded_nodes"]:
                stop_reason, budget_exhausted = "maximum_expanded_nodes", True
                break
            node = queue.popleft()
            if len(node.path) >= job["maximum_search_depth"]:
                continue
            counters["expanded_nodes"] += 1
            next_witness = witness_of.get(node.keys["both"])
            if next_witness is not None:
                counters["witness_injections"] += 1
            candidates = ordered_candidates(target["candidate_panel"], next_witness)
            children: list[dict[str, Any]] = []
            runtime: dict[int, tuple[Any, int]] = {}
            for candidate_position, tactic in enumerate(candidates):
                if counters["tactic_invocations"] >= job["maximum_tactic_invocations"]:
                    stop_reason, budget_exhausted = "maximum_tactic_invocations", True
                    break
                if clock() >= job["policy_timeout_seconds"]:
                    stop_reason, budget_exhausted = "policy_timeout", True
                    break
                try:
                    if session.stale:
                        restart("tactic_timeout")
                    state = state_for(node)
                except RestartLimit:
                    stop_reason, budget_exhausted = "session_restart_limit", True
                    break
                counters["tactic_invocations"] += 1
                result = session.run(state, tactic)
                row = {
                    "expanded_node_ordinal": counters["expanded_nodes"], "parent_depth": len(node.path),
                    "parent_endpoint_key": node.keys["text"], "parent_struct_key": node.keys["struct"],
                    "candidate_position_executed": candidate_position, "session_generation": session.generation,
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
                    proof_elapsed = clock()
                    stop_reason = "proved"
                    break
                if result["kind"] == "tactic_state":
                    counters["successful_nonterminal_transitions"] += 1
                    keys = keys_of(result)
                    row.update({"endpoint_key": keys["text"], "struct_key": keys["struct"], "both_key": keys["both"]})
                    for k in KEYS:
                        observed[k].add(keys[k])
                    runtime[len(children)] = (result["state_obj"], session.generation)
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
                for group in key_groups(children, kind):
                    counters["divergent_choices"] += any(int(c["child_index"]) in chosen for c in group[1:])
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
                if keys["both"] in node.ancestor_both_keys:
                    counters["cycle_children_rejected"] += 1
                    continue
                if keys["text"] in node.ancestor_text_keys:
                    counters["children_text_equal_to_ancestor_with_other_structure"] += 1
                state_obj, generation = runtime[int(child["child_index"])]
                queue.append(SearchNode(state_obj, generation, keys, node.path + [str(child["tactic"])],
                                        node.path_keys + [keys], node.ancestor_both_keys | {keys["both"]},
                                        node.ancestor_text_keys | {keys["text"]}))
                remember(keys)
            counters["maximum_queue_size"] = max(counters["maximum_queue_size"], len(queue))
        value.update({"lean_process_pids": list(session.lean_pids), "initial_endpoint_key": initial_keys["text"],
                      "initial_struct_key": initial_keys["struct"], "initial_both_key": initial_keys["both"]})
    except ReplayMismatch as error:
        operational_failure, stop_reason = True, "session_replay_mismatch"
        value.update({"operational_error_type": "ReplayMismatch", "operational_error_tail": str(error)[-4000:]})
    except Exception as error:
        operational_failure, stop_reason = True, "dojo_initialization_or_worker_exception"
        value.update({"operational_error_type": type(error).__name__,
                      "operational_error_sha256": json_sha256(str(error)),
                      "operational_error_tail": str(error)[-4000:]})
    finally:
        if search_started is not None:
            search_finished = time.monotonic()
        if session is not None:
            session.close()
    elapsed = time.monotonic() - started
    value.update(counters)
    value.update({
        "solved": solved, "proof": proof, "proof_length": len(proof) if proof is not None else None,
        "multi_step_solved": proof is not None and len(proof) >= MIN_WITNESS_DEPTH,
        "time_to_first_proof_seconds_descriptive": proof_elapsed,
        "search_wall_clock_seconds_descriptive": (search_finished - search_started
                                                  if search_started is not None and search_finished is not None
                                                  else None),
        "policy_clock_seconds_descriptive": (search_finished - search_started - paused
                                             if search_started is not None and search_finished is not None else None),
        "restart_and_replay_seconds_descriptive": paused,
        "environment_initialization_seconds_descriptive": (initialization_finished - started
                                                           if initialization_finished is not None else None),
        "wall_clock_seconds_descriptive": elapsed, "budget_exhausted": budget_exhausted,
        "operational_failure": operational_failure, "coverage_evaluable": not operational_failure,
        "efficiency_evaluable": not operational_failure, "stop_reason": stop_reason,
        "restart_events": restart_events,
        "unique_observed_endpoint_keys": sorted(observed["text"]),
        "unique_observed_endpoint_count": len(observed["text"]),
        "unique_observed_structure_count": len(observed["struct"]),
        "unique_observed_both_count": len(observed["both"]),
        "transition_rows": transition_rows,
        "all_tactic_invocations_actual": len(transition_rows) == counters["tactic_invocations"],
        "fresh_policy_worker_process": True,
        "fresh_lean_session_process": bool(value.get("lean_process_pids")) and value["lean_process_pids"][0] is not None,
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
