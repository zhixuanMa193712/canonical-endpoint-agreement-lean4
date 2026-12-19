"""Replay the authored proof of one Exp71 root through the Exp70 REPL and record the keys of its states.

The search recognizes the next authored step by the both key of a node, so it
needs the structure key of every state on the authored path. This worker opens
the root in a fresh LeanDojo session with the Exp70 REPL, runs the authored
steps one by one, and records the text, structure and both keys before and
after each step. The root qualifies when

- the initial state has the text key recorded for the root,
- before and after every step the text key is the one Exp68 recorded when it
  replayed the same proof (exp68_live_witness_steps),
- every step but the last leaves goals and the last one closes the proof, and
- every state on the path has a structure key.

No search policy runs here. The receipt is never overwritten.
"""
from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path
from typing import Any

from experiment71_dojo import Session, canonical_repo, load_lean_dojo, theorem_for, use_repl
from experiment71_protocol import (
    PROTOCOL_VERSION, REQUALIFY_SCHEMA, TACTIC_TIMEOUT_SECONDS, VERSION, atomic_json_dump, child_keys, json_sha256,
    read_json, seal,
)


def keys_of(result: dict[str, Any]) -> dict[str, str] | None:
    if result.get("struct_key") is None:
        return None
    return child_keys(str(result["text_key"]), str(result["struct_key"]))


def requalify(inp: dict[str, Any], output: Path) -> dict[str, Any]:
    if output.exists():
        raise FileExistsError("Exp71 requalification receipt overwrite is forbidden")
    target = inp["target"]
    if inp.get("input_identity_sha256") != json_sha256({k: v for k, v in inp.items() if k != "input_identity_sha256"}):
        raise ValueError("Exp71 requalification input changed")
    started = time.monotonic()
    value: dict[str, Any] = {
        "schema": REQUALIFY_SCHEMA, "version": VERSION, "protocol_version": PROTOCOL_VERSION,
        "stage": inp["stage"], "target_id": target["target_id"], "theorem_id": target["theorem_id"],
        "target_record_sha256": target["record_sha256"], "attempt_ordinal": inp["attempt_ordinal"],
        "input_identity_sha256": inp["input_identity_sha256"], "worker_pid": os.getpid(),
        "search_policies_executed": 0,
    }
    steps: list[dict[str, Any]] = []
    qualified, reason, operational = False, None, False
    session = None
    try:
        api = load_lean_dojo()
        value["lean_path_library"] = use_repl()
        repo = canonical_repo(api)
        session = Session(api, theorem_for(api, repo, target), TACTIC_TIMEOUT_SECONDS)
        initial = session.open()
        value["initialization_seconds_descriptive"] = time.monotonic() - started
        state, keys = initial["state_obj"], keys_of(initial)
        value["initial_text_key"] = initial["text_key"]
        value["initial_struct_key"] = initial.get("struct_key")
        if initial["text_key"] != target["live_initial_endpoint_key"]:
            reason = "initial_text_key_differs"
        elif keys is None:
            reason = "structure_key_unavailable"
        else:
            value["initial_both_key"] = keys["both"]
            recorded = target["exp68_live_witness_steps"]
            for index, step in enumerate(recorded):
                last = index == len(recorded) - 1
                row: dict[str, Any] = {"step_index": index, "tactic": step["tactic"], "before": keys}
                if keys["text"] != step["before_endpoint_key"]:
                    reason = f"text_key_before_step_{index}_differs"
                    steps.append(row)
                    break
                result = session.run(state, step["tactic"])
                row.update({"kind": result["kind"], "elapsed_seconds_descriptive": result.get(
                    "elapsed_seconds_descriptive")})
                if result["kind"] in ("operational_exception", "unexpected_result"):
                    operational, reason = True, f"operational_failure_at_step_{index}"
                    row["error_tail"] = result.get("error_tail")
                    steps.append(row)
                    break
                if last:
                    steps.append(row)
                    if result["kind"] != "proof_finished":
                        reason = f"last_step_{result['kind']}"
                    break
                if result["kind"] != "tactic_state":
                    reason = f"step_{index}_{result['kind']}"
                    steps.append(row)
                    break
                after = keys_of(result)
                row["after"] = after
                steps.append(row)
                if result["text_key"] != step["after_endpoint_key"]:
                    reason = f"text_key_after_step_{index}_differs"
                    break
                if after is None:
                    reason = f"structure_key_unavailable_after_step_{index}"
                    break
                state, keys = result["state_obj"], after
            else:
                reason = "no_steps"
            if reason is None:
                qualified = True
    except Exception as error:
        operational, reason = True, "dojo_initialization_or_worker_exception"
        value.update({"error_type": type(error).__name__, "error_sha256": json_sha256(str(error)),
                      "error_tail": str(error)[-4000:]})
    finally:
        if session is not None:
            session.close()
    both_map: dict[str, str] = {}
    collisions = 0
    if qualified:
        for row in steps:
            both = row["before"]["both"]
            if both in both_map and both_map[both] != row["tactic"]:
                collisions += 1
            both_map.setdefault(both, row["tactic"])
    value.update({
        "qualified": qualified, "reason": reason, "operational_failure": operational,
        "steps": steps, "live_witness_next_tactic_by_both": both_map if qualified else None,
        "witness_both_key_collisions": collisions,
        "witness_text_groups_split_by_structure": (
            sum(len({r["before"]["struct"] for r in steps if r["before"]["text"] == t}) > 1
                for t in {r["before"]["text"] for r in steps}) if qualified else None),
        "wall_clock_seconds_descriptive": time.monotonic() - started,
    })
    atomic_json_dump(seal(value), output)
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    row = requalify(read_json(args.input), Path(args.output).resolve())
    print(json.dumps({k: row[k] for k in ("target_id", "qualified", "reason")}))
