"""Freeze the Exp74 protocol before any formal candidate is executed in Lean.

The protocol binds the package code, the generation protocol, the formal beam
outputs and candidates, the verified checkouts, the preflight receipt, the
strict success rule, the analysis plan and the resource limits. An existing
protocol is never overwritten: an infrastructure fix after freezing uses a new
artifact root with a fix suffix.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path
from typing import Any

from experiment74_protocol import (
    ARTIFACT_ROOT, BOOTSTRAP_REPLICATES, BOOTSTRAP_SEED, CHUNK_SIZE, DEFAULT_JOBS, DEFAULT_LEAN_TIMEOUT,
    EXP65_LEAN_WORKER_SHA256, EXP67_RESULTS, GENERATION_FILES, IMPLEMENTATION_GROUP_EXTENDED, PACKAGE_ROOT,
    PRIMARY_WIDTH, PROTOCOL_VERSION, STRICT_RULE, TARGET_TOOLCHAIN, VERSION, WIDTHS, assert_sealed, atomic_json_dump,
    file_sha256, implementation_locks, read_json, seal,
)

FROZEN_FILES = ("inputs/receipt.json", "inputs/formal.jsonl", "frozen/generation_protocol.json",
                "generation/formal/receipt.json", "candidates/formal.jsonl", "candidates/formal_receipt.json",
                "environment/preparation.json", "environment/checkout_map.json", "preflight/preflight.json")

ANALYSIS_PLAN = {
    "model": "the ReProver tactic generator, beam search with 2, 4, 8, 16, 32 and 64 beams at every root",
    "arms": {"start": "Exp65 roots at theorem starts", "middle": "Exp66 roots",
             "all": "every formal root (start, middle, and Exp65 roots not at a theorem start)"},
    "frames": ["case_series", "strict_frame"],
    "criteria": {"strict": "the frozen strict rule of Exp65 (primary)", "lenient": "the archived rule"},
    "representations": {"text": "the textual key", "struct": "the structural key",
                        "both": "equal textual and equal structural key"},
    "width_candidates": "the candidates of width w are the distinct outputs of the beam search with w beams",
    "root_evaluable": "every chunk of the root has a row that is evaluable under the criterion",
    "per_root_and_width": {
        "b": "distinct candidates of width w at the root",
        "k": "of those, the candidates that succeed under the criterion and reach a changed state with goals remaining",
        "u": "distinct states among those k",
        "duplicate_share": "(k - u) / k, defined when k >= 1",
        "saved_calls": "b * (k - u)",
        "nonterminal_positive": "two textually different candidates of width w succeed and reach the same changed "
                                "state with goals remaining",
        "duplicate_composition": "each of the k - u duplicates classified against the first candidate, in beam "
                                 "order, that reached the same state: same tactic name, same implementation group, "
                                 "different groups",
    },
    "primary": f"width {PRIMARY_WIDTH}, strict rule: the repository-equal-weight nonterminal positive rate and mean "
               "duplicate share, by arm and frame, for the three representations, with two-level bootstrap "
               "intervals (repositories, then roots within repositories)",
    "secondary": ["the same measures for widths 2, 4, 8, 16 and 32 (the width curve)",
                  "the paired difference per root, beam search with 64 beams minus Exp67's 64 samples at "
                  "temperature 1.0 (Exp67 rows of the same roots, same measurement program)",
                  "the duplicate composition", "saved calls", "the lenient rule"],
    "exp67_results": {"name": EXP67_RESULTS["name"], "sha256": EXP67_RESULTS["sha256"]},
    "implementation_groups": IMPLEMENTATION_GROUP_EXTENDED,
    "bootstrap_seed": BOOTSTRAP_SEED, "bootstrap_replicates": BOOTSTRAP_REPLICATES,
}


def freeze(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    target = root / "frozen/protocol.json"
    if target.exists():
        raise FileExistsError(f"protocol already frozen: {target}")
    generation_protocol = read_json(root / "frozen/generation_protocol.json")
    assert_sealed(generation_protocol, "generation protocol")
    if generation_protocol["generation_locks"] != implementation_locks(GENERATION_FILES):
        raise ValueError("the generation code changed after the generation freeze")
    generation = read_json(root / "generation/formal/receipt.json")
    assert_sealed(generation, "formal generation receipt")
    if generation.get("generation_complete") is not True or \
            generation["generation_protocol_sha256"] != file_sha256(root / "frozen/generation_protocol.json"):
        raise ValueError("the formal generation is incomplete or did not run under the frozen protocol")
    candidates = read_json(root / "candidates/formal_receipt.json")
    assert_sealed(candidates, "formal candidates receipt")
    if candidates["candidates_sha256"] != file_sha256(root / "candidates/formal.jsonl"):
        raise ValueError("formal candidates changed after they were built")
    preparation = read_json(root / "environment/preparation.json")
    assert_sealed(preparation, "preparation receipt")
    if read_json(root / "preflight/preflight.json").get("preflight_passed") is not True:
        raise ValueError("preflight did not pass; do not freeze")
    if file_sha256(PACKAGE_ROOT / "Experiment65StrictWorker.lean") != EXP65_LEAN_WORKER_SHA256:
        raise ValueError("the measurement worker is not version 2 of the Exp65 worker")
    value = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION,
        "frozen_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "toolchain": TARGET_TOOLCHAIN, "measurement_worker_sha256": EXP65_LEAN_WORKER_SHA256,
        "implementation_locks": implementation_locks(),
        "frozen_files": {relative: file_sha256(root / relative) for relative in FROZEN_FILES},
        "candidate_totals": candidates["totals"], "widths": list(WIDTHS),
        "repositories_verified": preparation["repositories_verified"],
        "strict_rule": STRICT_RULE, "analysis_plan": ANALYSIS_PLAN,
        "resources": {
            "parallel_processes": args.jobs, "lean_process_timeout_seconds": args.lean_timeout,
            "chunk_size": CHUNK_SIZE, "heartbeats": "Lean default per branch, recorded in each row",
            "attempts_per_chunk": 1, "retry_after_interruption": False,
            "operational_retry": "one sequential retry, after the parallel pass, for a chunk whose Lean "
                                 "process was killed by a signal; timeouts and all other outcomes are final",
        },
    })
    atomic_json_dump(value, target)
    print(json.dumps({"protocol_sha256": file_sha256(target), "frozen_at_utc": value["frozen_at_utc"],
                      "candidate_totals": value["candidate_totals"]}, indent=2))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--jobs", type=int, default=DEFAULT_JOBS)
    parser.add_argument("--lean-timeout", type=int, default=DEFAULT_LEAN_TIMEOUT)
    return parser.parse_args()


if __name__ == "__main__":
    freeze(parse_args())
