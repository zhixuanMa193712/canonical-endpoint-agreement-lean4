"""Open one ranked Exp72 candidate in a fresh LeanDojo session through the Exp70 REPL and record its initial state.

A candidate qualifies when the session opens within the limits of the search
(30 s per request, as every search will use), the initial state has a
structure key, and the state is not already solved. Nothing else runs: no
tactic, no generator. The receipt is never overwritten.
"""
from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path
from typing import Any

from experiment72_dojo import Session, canonical_repo, load_lean_dojo, theorem_for, use_repl
from experiment72_protocol import (
    GENERATOR, PROTOCOL_VERSION, QUALIFY_SCHEMA, TACTIC_TIMEOUT_SECONDS, VERSION, atomic_json_dump, both_key,
    json_sha256, read_json, seal,
)


def qualify(inp: dict[str, Any], output: Path) -> dict[str, Any]:
    if output.exists():
        raise FileExistsError("Exp72 qualification receipt overwrite is forbidden")
    if inp.get("input_identity_sha256") != json_sha256({k: v for k, v in inp.items() if k != "input_identity_sha256"}):
        raise ValueError("Exp72 qualification input changed")
    row = inp["candidate"]
    started = time.monotonic()
    value: dict[str, Any] = {
        "schema": QUALIFY_SCHEMA, "version": VERSION, "protocol_version": PROTOCOL_VERSION,
        "target_id": row["target_id"], "theorem_id": row["theorem_id"], "rank": row["rank"],
        "candidate_record_sha256": row["record_sha256"], "attempt_ordinal": inp["attempt_ordinal"],
        "input_identity_sha256": inp["input_identity_sha256"], "worker_pid": os.getpid(),
        "tactics_executed": 0, "generator_used": False,
    }
    qualified, reason, operational = False, None, False
    session = None
    try:
        api = load_lean_dojo()
        value["lean_path_library"] = use_repl()
        repo = canonical_repo(api)
        session = Session(api, theorem_for(api, repo, row), TACTIC_TIMEOUT_SECONDS)
        initial = session.open()
        value["initialization_seconds_descriptive"] = time.monotonic() - started
        text = initial["state_text"]
        value.update({"initial_text_key": initial["text_key"], "initial_struct_key": initial.get("struct_key"),
                      "initial_state_sha256": initial["state_sha256"], "initial_state_chars": len(text),
                      "initial_state_utf8_bytes": len(text.encode("utf-8")),
                      "model_input_would_be_truncated": len(text.encode("utf-8")) > GENERATOR["max_input_tokens"]})
        if initial.get("struct_key") is None:
            reason = "structure_key_unavailable"
        elif not text.strip() or text.strip() == "no goals":
            reason = "no_goal_at_the_root"
        else:
            value["initial_both_key"] = both_key(initial["text_key"], initial["struct_key"])
            qualified = True
    except Exception as error:
        message = str(error)
        operational = True
        reason = "dojo_did_not_open"
        value.update({"error_type": type(error).__name__, "error_sha256": json_sha256(message),
                      "error_tail": message[-4000:]})
    finally:
        if session is not None:
            session.close()
    value.update({"qualified": qualified, "reason": reason, "operational_failure": operational,
                  "wall_clock_seconds_descriptive": time.monotonic() - started})
    atomic_json_dump(seal(value), output)
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    result = qualify(read_json(args.input), Path(args.output).resolve())
    print(json.dumps({k: result[k] for k in ("target_id", "qualified", "reason")}))
