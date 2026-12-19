"""Freeze the Exp65 protocol before any formal root is executed.

The protocol binds the package code, the frame, the preparation and preflight
receipts, the strict success rule, the analysis plan, the seeds and the
resource limits. An existing protocol is never overwritten: an infrastructure
fix after freezing uses a new artifact root with a fix suffix.

This is the freeze of correction fix1. It refuses unless the root was made by
make_fix1_root.py from the first root, the copied frame and environment
records are unchanged, the frame is the first root's frame, the measurement
program is version 2, and the resources equal the first root's. The protocol
records the correction and the first root's protocol hash.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path
from typing import Any

from experiment65_protocol import (
    ARTIFACT_ROOT, BOOTSTRAP_REPLICATES, BOOTSTRAP_SEED, CANDIDATES_PER_ROOT, EXP51_LIVE_WORKER_SHA256,
    FIX, LEAN_FILE_NAME, PACKAGE_ROOT, PROTOCOL_VERSION, STRICT_RULE, TARGET_TOOLCHAIN, VERSION,
    assert_sealed, atomic_json_dump, file_sha256, implementation_locks, read_json, seal,
)
from make_fix1_root import check_fix1_receipt

ANALYSIS_PLAN = {
    "frames": ["case_series", "strict_frame"],
    "criteria": {
        "lenient": "archived rule; roots that are lenient-evaluable",
        "strict": "frozen strict rule; roots that are strictly evaluable (primary)",
        "strict_all": "frozen strict rule on all lenient-evaluable roots, strictly unevaluable roots negative",
        "audit_clean": "archived rule after removing branches whose lenient audit shows self-reference, "
                       "recursive self-use, sorry or an error message",
    },
    "views": {"full": "the 23-program panel", "dedup": "direct suggestions removed, one program per genealogy group"},
    "representations": ["text", "struct", "raw"],
    "labels": {"head": "lexical tactic head (primary)", "implementation": "implementation group"},
    "witness": "two candidates with different labels that succeed under the criterion and reach the same "
               "changed endpoint; a root is positive if it has a witness and nonterminal positive if a "
               "witness endpoint has goals remaining",
    "primary_cells": "positive and nonterminal positive roots under strict, for full and dedup views, "
                     "text and struct representations, head labels, with the paired change from lenient",
    "summaries": "counts; equal-weight repository mean; two-level bootstrap (repositories, then roots "
                 "within repositories) with shared resampling indices across cells; case series also a "
                 "t-interval over the four repository rates",
    "paired_changes": "per root, positive-to-negative and negative-to-positive counts from lenient to strict",
    "exact_question_mark": "strict success rate of exact? among roots at theorem starts and elsewhere",
    "failure_reasons": "first failing condition of the strict rule, by program",
    "sensitivity": ["remove exact? from the panel", "remove roots that used the command environment "
                    "fallback", "equal weight per source file", "leave one repository out"],
    "bootstrap_seed": BOOTSTRAP_SEED,
    "bootstrap_replicates": BOOTSTRAP_REPLICATES,
}


def freeze(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    target = root / "frozen/protocol.json"
    if target.exists():
        raise FileExistsError(f"protocol already frozen: {target}")
    fix_receipt = check_fix1_receipt(root)
    first_root = Path(fix_receipt["predecessor_root"])
    first = read_json(first_root / "frozen/protocol.json")
    if file_sha256(PACKAGE_ROOT / LEAN_FILE_NAME) != FIX["worker_sha256"]:
        raise ValueError("the measurement program is not version 2")
    frame_receipt = read_json(root / "frame/frame_receipt.json")
    assert_sealed(frame_receipt, "frame receipt")
    for name, sha in frame_receipt["files"].items():
        if file_sha256(root / "frame" / name) != sha:
            raise ValueError(f"frame file changed after it was built: {name}")
    preparation = read_json(root / "environment/preparation.json")
    assert_sealed(preparation, "preparation receipt")
    preflight = read_json(root / "preflight/preflight.json")
    assert_sealed(preflight, "preflight receipt")
    if not preflight.get("preflight_passed"):
        raise ValueError("preflight did not pass; do not freeze")
    if preflight.get("lean_worker_sha256") != file_sha256(PACKAGE_ROOT / "Experiment65StrictWorker.lean"):
        raise ValueError("the Lean worker changed after preflight")
    if (frame_receipt["frame_identity_sha256"] != first["frame_identity_sha256"]
            or frame_receipt["files"] != first["frame_files"]
            or file_sha256(root / "frame/frame_receipt.json") != first["frame_receipt_sha256"]):
        raise ValueError("the frame differs from the first root's frame")
    if file_sha256(root / "environment/preparation.json") != first["preparation_sha256"]:
        raise ValueError("the preparation receipt differs from the first root's")
    jobs = first["resources"]["parallel_roots"] if args.jobs is None else args.jobs
    lean_timeout = (first["resources"]["lean_process_timeout_seconds"] if args.lean_timeout is None
                    else args.lean_timeout)
    if (jobs, lean_timeout) != (first["resources"]["parallel_roots"],
                                first["resources"]["lean_process_timeout_seconds"]):
        raise ValueError("fix1 keeps the first root's resources (parallel roots and Lean timeout)")
    if STRICT_RULE != first["strict_rule"] or ANALYSIS_PLAN != first["analysis_plan"]:
        raise ValueError("fix1 keeps the first root's strict rule and analysis plan")
    value = seal({
        "version": VERSION,
        "protocol_version": PROTOCOL_VERSION,
        "frozen_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "toolchain": TARGET_TOOLCHAIN,
        "candidates_per_root": CANDIDATES_PER_ROOT,
        "exp51_live_worker_sha256_copied": EXP51_LIVE_WORKER_SHA256,
        "implementation_locks": implementation_locks(),
        "frame_receipt_sha256": file_sha256(root / "frame/frame_receipt.json"),
        "frame_files": frame_receipt["files"],
        "frame_identity_sha256": frame_receipt["frame_identity_sha256"],
        "preparation_sha256": file_sha256(root / "environment/preparation.json"),
        "checkout_map_sha256": preparation["checkout_map_sha256"],
        "repositories_prepared": preparation["repositories_prepared"],
        "repositories_expected": preparation["repositories_expected"],
        "preflight_sha256": file_sha256(root / "preflight/preflight.json"),
        "header_failures": preflight["headers"]["failed"],
        "strict_rule": STRICT_RULE,
        "analysis_plan": ANALYSIS_PLAN,
        "fix": {**FIX, "predecessor_root": str(first_root),
                "fix1_receipt_sha256": file_sha256(root / "fix/fix1_receipt.json")},
        "resources": {
            "parallel_roots": jobs,
            "lean_process_timeout_seconds": lean_timeout,
            "heartbeats": "Lean default per branch, recorded in each row",
            "attempts_per_root": 1,
            "retry_after_interruption": False,
            "operational_retry": "one sequential retry, after the parallel pass, for a root whose Lean "
                                 "process was killed by a signal; timeouts and all other outcomes are final",
        },
    })
    atomic_json_dump(value, target)
    print(json.dumps({"protocol_sha256": file_sha256(target), "frozen_at_utc": value["frozen_at_utc"],
                      "repositories_prepared": value["repositories_prepared"],
                      "header_failures": len(value["header_failures"])}, indent=2))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--jobs", type=int, default=None, help="default and only value: the first root's")
    parser.add_argument("--lean-timeout", type=int, default=None, help="default and only value: the first root's")
    return parser.parse_args()


if __name__ == "__main__":
    freeze(parse_args())
