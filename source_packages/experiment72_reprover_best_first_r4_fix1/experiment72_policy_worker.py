"""Execute one frozen Exp72 search policy for one root: best-first search with ReProver's proposals.

The loop follows LeanDojo's best-first prover.
- The open node with the highest sum of tactic log-probabilities along its path
  is expanded next; ties go to the node created first.
- At an expanded node, the proposals of its text key are taken from the cache of
  the root, or generated once and cached (experiment72_generator_client). Every
  proposal is run in beam order, except blocked ones (sorry, admit, code that
  leaves Lean), which are recorded and not run.
- The first proof ends the search. A new state becomes a node with priority
  parent priority + tactic score, unless its both key equals that of an ancestor
  (rejected, every policy) or the policy merges it with a node already created
  (text or both key; the earlier node keeps its priority).
- Budgets: 1,024 tactic calls, 256 expansions, 600 s of Lean time per search,
  30 s per tactic. Generation, session restarts and path replays are not
  charged to the clock, and replayed tactics are not charged to the calls.
- After a tactic timeout the session is replaced and the path of the node is
  replayed before the next tactic, as in Exp71.

The receipt records every expansion (node, keys, priority, proposal file) and
every executed tactic with the keys of its result and what became of the child.
"""
from __future__ import annotations

import argparse
import heapq
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from experiment72_dojo import Session, canonical_repo, load_lean_dojo, theorem_for, use_repl
from experiment72_generator_client import GeneratorClient, GeneratorError, proposal_file_sha, proposals_for
from experiment72_protocol import (
    JOB_SCHEMA, KEYS, MAX_SESSION_RESTARTS, MIN_MULTISTEP, POLICY_KEY, PROTOCOL_VERSION, VERSION, atomic_json_dump,
    blocked, child_keys, json_sha256, read_json, seal,
)


class ReplayMismatch(RuntimeError):
    pass


class RestartLimit(RuntimeError):
    pass


@dataclass
class Node:
    node_id: int
    state_obj: Any
    generation: int
    keys: dict[str, str]
    raw_sha256: str
    text: str
    path: list[str]
    path_keys: list[dict[str, str]]
    ancestors_both: frozenset[str]
    priority: float
    parent_id: int | None


def run_search(inp: dict[str, Any], output: Path) -> dict[str, Any]:
    if output.exists():
        raise FileExistsError("Exp72 policy receipt overwrite is forbidden")
    job, target = inp["job"], inp["target"]
    if (inp.get("input_identity_sha256") != json_sha256({k: v for k, v in inp.items() if k != "input_identity_sha256"})
            or job.get("job_identity_sha256") != json_sha256({k: v for k, v in job.items() if k != "job_identity_sha256"})
            or job.get("target_id") != target.get("target_id")
            or job.get("merge_key") != POLICY_KEY.get(job.get("policy"))):
        raise ValueError("Exp72 policy worker input changed")
    root = Path(inp["artifact_root"])
    stage, policy = job["stage"], job["policy"]
    kind = POLICY_KEY.get(policy)
    started = time.monotonic()
    value: dict[str, Any] = {
        "schema": JOB_SCHEMA, "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage,
        "job": job, "job_id": job["job_id"], "target_id": target["target_id"], "theorem_id": target["theorem_id"],
        "policy": policy, "merge_key": kind, "input_identity_sha256": inp["input_identity_sha256"],
        "generator_receipt_sha256": inp["generator_receipt_sha256"], "worker_pid": os.getpid(),
        "attempt_ordinal": 1, "retry_permitted": False, "authored_steps_used": False,
        "scientific_retry_count": 0, "manual_reconciliation_count": 0,
    }
    session: Session | None = None
    client: GeneratorClient | None = None
    search_started = search_finished = proof_elapsed = None
    paused = 0.0
    counters = {
        "expansions": 0, "tactic_invocations": 0, "blocked_proposals": 0, "proposals_offered": 0,
        "proposal_files_generated": 0, "proposal_files_reused": 0, "generation_seconds_descriptive": 0.0,
        "successful_nonterminal_transitions": 0, "lean_rejections": 0, "proofs_given_up": 0, "tactic_timeouts": 0,
        "nodes_created": 1, "cycle_children_rejected": 0, "merged_children": 0,
        "merged_children_with_other_structure": 0, "merged_children_with_other_raw_text": 0,
        "struct_key_unavailable": 0, "maximum_queue_size": 1, "session_restarts": 0, "replayed_tactic_invocations": 0,
    }
    observed: dict[str, set[str]] = {k: set() for k in KEYS}
    created: dict[str, dict[str, Node]] = {k: {} for k in KEYS}   # first node created for each key
    expansions: list[dict[str, Any]] = []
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
        return child_keys(str(result["text_key"]), str(struct))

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

    def state_for(node: Node) -> Any:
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
        client = GeneratorClient(inp["generator_socket"])
        session = Session(api, theorem_for(api, repo, target), job["tactic_timeout_seconds"])
        initial = session.open()
        if initial["text_key"] != target["initial_text_key"]:
            raise ValueError("Exp72 live initial text key differs from the qualification")
        initial_keys = keys_of(initial)
        if initial_keys["struct"] != target["initial_struct_key"]:
            raise ValueError("Exp72 live initial structure key differs from the qualification")
        root_state["obj"] = initial["state_obj"]
        search_started = time.monotonic()
        value["environment_initialization_seconds_descriptive"] = search_started - started
        root_node = Node(0, initial["state_obj"], session.generation, initial_keys, initial["state_sha256"],
                         initial["state_text"], [], [], frozenset({initial_keys["both"]}), 0.0, None)
        heap: list[tuple[float, int, Node]] = [(-0.0, 0, root_node)]
        for k in KEYS:
            observed[k].add(initial_keys[k])
            created[k][initial_keys[k]] = root_node
        while heap:
            if counters["tactic_invocations"] >= job["maximum_tactic_invocations"]:
                stop_reason, budget_exhausted = "maximum_tactic_invocations", True
                break
            if counters["expansions"] >= job["maximum_expansions"]:
                stop_reason, budget_exhausted = "maximum_expansions", True
                break
            if clock() >= job["policy_timeout_seconds"]:
                stop_reason, budget_exhausted = "policy_timeout", True
                break
            _, _, node = heapq.heappop(heap)
            t0 = time.monotonic()
            try:
                record, generated = proposals_for(root, stage, target["target_id"], node.keys["text"], node.text,
                                                  client, inp["generator_receipt_sha256"])
            except GeneratorError as error:
                operational_failure, stop_reason = True, "generator_failure"
                value.update({"operational_error_type": "GeneratorError", "operational_error_tail": str(error)[-4000:]})
                break
            spent = time.monotonic() - t0
            paused += spent
            counters["expansions"] += 1
            counters["proposal_files_generated" if generated else "proposal_files_reused"] += 1
            counters["generation_seconds_descriptive"] += spent if generated else 0.0
            expansion = {
                "expansion_ordinal": counters["expansions"], "node_id": node.node_id, "parent_node_id": node.parent_id,
                "depth": len(node.path), "priority": node.priority, "text_key": node.keys["text"],
                "struct_key": node.keys["struct"], "both_key": node.keys["both"], "raw_state_sha256": node.raw_sha256,
                "proposal_file_sha256": proposal_file_sha(root, stage, target["target_id"], node.keys["text"]),
                "proposals_sha256": record["proposals_sha256"], "proposals": len(record["tactics"]),
                "proposals_generated_here": generated, "blocked_indices": [],
            }
            expansions.append(expansion)
            for index, (tactic, score) in enumerate(zip(record["tactics"], record["scores"])):
                counters["proposals_offered"] += 1
                if blocked(tactic):
                    counters["blocked_proposals"] += 1
                    expansion["blocked_indices"].append(index)
                    continue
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
                    "expansion_ordinal": counters["expansions"], "proposal_index": index, "tactic": tactic,
                    "score": score, "kind": result["kind"], "session_generation": session.generation,
                    "endpoint_key": None, "struct_key": None, "both_key": None, "raw_state_sha256": None,
                    "child": None, "child_node_id": None, "merged_into_node_id": None,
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
                    row.update({"endpoint_key": keys["text"], "struct_key": keys["struct"], "both_key": keys["both"],
                                "raw_state_sha256": result["state_sha256"]})
                    for k in KEYS:
                        observed[k].add(keys[k])
                    if keys["both"] in node.ancestors_both:
                        counters["cycle_children_rejected"] += 1
                        row["child"] = "cycle"
                        continue
                    if kind is not None and keys[kind] in created[kind]:
                        keeper = created[kind][keys[kind]]
                        counters["merged_children"] += 1
                        counters["merged_children_with_other_structure"] += keeper.keys["struct"] != keys["struct"]
                        counters["merged_children_with_other_raw_text"] += keeper.raw_sha256 != result["state_sha256"]
                        row.update({"child": "merged", "merged_into_node_id": keeper.node_id})
                        continue
                    child = Node(counters["nodes_created"], result["state_obj"], session.generation, keys,
                                 result["state_sha256"], result["state_text"], node.path + [tactic],
                                 node.path_keys + [keys], node.ancestors_both | {keys["both"]},
                                 node.priority + float(score), node.node_id)
                    counters["nodes_created"] += 1
                    for k in KEYS:
                        created[k].setdefault(keys[k], child)
                    heapq.heappush(heap, (-child.priority, child.node_id, child))
                    row.update({"child": "created", "child_node_id": child.node_id})
                elif result["kind"] == "lean_rejection":
                    counters["lean_rejections"] += 1
                elif result["kind"] == "proof_given_up":
                    counters["proofs_given_up"] += 1
                elif result["kind"] == "tactic_timeout":
                    counters["tactic_timeouts"] += 1
                else:
                    operational_failure, stop_reason = True, "operational_failure_during_tactic"
                    value.update({"operational_error_kind": result["kind"],
                                  "operational_error_type": result.get("error_type"),
                                  "operational_error_tail": result.get("error_tail")})
                    break
            if solved or operational_failure or budget_exhausted:
                break
            counters["maximum_queue_size"] = max(counters["maximum_queue_size"], len(heap))
        value.update({"lean_process_pids": list(session.lean_pids), "initial_endpoint_key": initial_keys["text"],
                      "initial_struct_key": initial_keys["struct"], "initial_both_key": initial_keys["both"],
                      "initial_raw_state_sha256": initial["state_sha256"]})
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
        if client is not None:
            client.close()
    value.update(counters)
    value.update({
        "solved": solved, "proof": proof, "proof_length": len(proof) if proof is not None else None,
        "multi_step_solved": proof is not None and len(proof) >= MIN_MULTISTEP,
        "time_to_first_proof_lean_seconds_descriptive": proof_elapsed,
        "policy_clock_seconds_descriptive": (search_finished - search_started - paused
                                             if search_started is not None and search_finished is not None else None),
        "paused_seconds_descriptive": paused,
        "wall_clock_seconds_descriptive": time.monotonic() - started, "budget_exhausted": budget_exhausted,
        "operational_failure": operational_failure, "coverage_evaluable": not operational_failure,
        "efficiency_evaluable": not operational_failure, "stop_reason": stop_reason,
        "restart_events": restart_events, "expansion_rows": expansions, "transition_rows": transition_rows,
        "unique_observed_counts": {k: len(observed[k]) for k in KEYS},
        "all_tactic_invocations_actual": len(transition_rows) == counters["tactic_invocations"],
        "fresh_policy_worker_process": True,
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
