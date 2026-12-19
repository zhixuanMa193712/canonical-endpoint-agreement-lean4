"""Freeze the Exp66 protocol before any candidate is executed at a frame root.

The protocol binds the package code, the verified checkouts, the enumeration,
the pool, the selected roots, the preflight receipt, the Exp65 results used as
the comparison arm, the strict success rule, the analysis plan, the seeds and
the resource limits. An existing protocol is never overwritten: an
infrastructure fix after freezing uses a new artifact root with a fix suffix.

This is the freeze of correction fix1. It refuses unless the root was made by
make_fix1_root.py from the first root, the copied records (checkouts,
enumeration, pool, qualification, frame) are unchanged and equal to the first
root's, the measurement program is version 2, the resources equal the first
root's, and the start arm is the audited Exp65 fix1 export of the same Exp65
frame. The protocol records the correction, the first root's protocol hash and
the hash of that export.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import zipfile
from pathlib import Path
from typing import Any

from experiment66_protocol import (
    ARTIFACT_ROOT, BOOTSTRAP_REPLICATES, BOOTSTRAP_SEED, CANDIDATES_PER_ROOT, ENUMERATE_FILE_NAME,
    EXP65_LEAN_WORKER_SHA256, EXP65_RESULTS, FIX, MZX_ROOT, PACKAGE_ROOT, PROTOCOL_VERSION, QUOTAS,
    SAMPLE_SEED, START_ARM_RESULTS, STRATA, STRICT_RULE, TARGET_TOOLCHAIN, VERSION, assert_sealed,
    atomic_json_dump, file_sha256, implementation_locks, read_json, seal,
)
from make_fix1_root import check_fix1_receipt

ANALYSIS_PLAN = {
    "frames": ["case_series", "strict_frame"],
    "arms": {
        "middle": "the Exp66 roots, steps in the middle of proofs",
        "start": "the Exp65 roots at theorem starts (position flag theoremStart), read from the "
                 "exported Exp65 results",
    },
    "criteria": {"strict": "the frozen strict rule of Exp65 (primary)", "lenient": "the archived rule"},
    "views": {"full": "the 23-program panel", "dedup": "direct suggestions removed, one program per genealogy group"},
    "representations": ["text", "struct"],
    "labels": {"head": "lexical tactic head (primary)", "implementation": "implementation group"},
    "witness": "as in Exp65: two candidates with different labels that succeed under the criterion and "
               "reach the same changed endpoint; a root is positive if it has a witness and nonterminal "
               "positive if a witness endpoint has goals remaining",
    "primary_estimand": "difference in the nonterminal positive rate, middle minus start, under the strict "
                        "rule with head labels, for the full and the deduplicated view and the textual and "
                        "structural representation: the difference is taken within each repository and "
                        "averaged over the repositories with equal weight",
    "secondary": ["the same difference for the positive rate", "the same differences under the lenient rule",
                  "the same differences with implementation labels",
                  "the difference for each stratum of the middle arm against the same start arm"],
    "intervals": "two-level bootstrap, repositories resampled jointly for both arms and roots resampled "
                 "within each repository and arm, shared indices across cells; case series also a "
                 "t-interval over the four repository differences",
    "descriptive": ["strictly evaluable roots", "roots using the command environment fallback",
                    "authored tactic heads at the middle roots", "strict failure reasons by program",
                    "exact? strict success at the middle roots"],
    "sensitivity": ["start arm with every Exp65 root", "middle arm without command-environment fallback roots",
                    "leave one repository out"],
    "bootstrap_seed": BOOTSTRAP_SEED,
    "bootstrap_replicates": BOOTSTRAP_REPLICATES,
}


def check_receipt(root: Path, relative: str, label: str) -> dict[str, Any]:
    value = read_json(root / relative)
    assert_sealed(value, label)
    return value


def check_start_arm(explicit: str | None) -> dict[str, Any]:
    """The Exp65 fix1 export: same Exp65 frame, same program, audit and fix1 comparison passed."""
    name, prefix = START_ARM_RESULTS["name"], START_ARM_RESULTS["prefix"]
    candidates = [Path(explicit)] if explicit else [MZX_ROOT / "exports" / name, MZX_ROOT / name]
    path = next((p for p in candidates if p.is_file()), None)
    if path is None:
        raise FileNotFoundError(f"Exp65 fix1 export not found; pass --start-results. Tried: {candidates}")
    with zipfile.ZipFile(path) as archive:
        protocol_bytes = archive.read(prefix + "frozen/protocol.json")
        protocol = json.loads(protocol_bytes.decode("utf-8"))
        audit = json.loads(archive.read(prefix + "audit/audit.json").decode("utf-8"))
        comparison = json.loads(archive.read(prefix + "comparison/fix1_comparison.json").decode("utf-8"))
        roots_sha = hashlib.sha256(archive.read(prefix + "frame/roots.json")).hexdigest()
    fix = protocol.get("fix") or {}
    if fix.get("predecessor_protocol_sha256") != START_ARM_RESULTS["predecessor_protocol_sha256"]:
        raise ValueError("the start-arm archive is not the fix1 of the first Exp65 root")
    if fix.get("worker_sha256") != START_ARM_RESULTS["worker_sha256"]:
        raise ValueError("the start-arm archive used another measurement program")
    if roots_sha != START_ARM_RESULTS["frame_roots_sha256"]:
        raise ValueError("the start-arm archive has another Exp65 frame")
    if audit.get("audit_passed") is not True or comparison.get("only_expected_differences") is not True:
        raise ValueError("the Exp65 fix1 audit or comparison did not pass")
    return {"name": name, "prefix": prefix, "sha256": file_sha256(path),
            "protocol_sha256": hashlib.sha256(protocol_bytes).hexdigest(),
            "frame_roots_sha256": roots_sha}


def freeze(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    target = root / "frozen/protocol.json"
    if target.exists():
        raise FileExistsError(f"protocol already frozen: {target}")
    fix_receipt = check_fix1_receipt(root)
    first_root = Path(fix_receipt["predecessor_root"])
    first = read_json(first_root / "frozen/protocol.json")
    start_arm = check_start_arm(args.start_results)
    preparation = check_receipt(root, "environment/preparation.json", "preparation receipt")
    enumeration = check_receipt(root, "enumeration/receipt.json", "enumeration receipt")
    pool = check_receipt(root, "pool/receipt.json", "pool receipt")
    frame = check_receipt(root, "frame/frame_receipt.json", "frame receipt")
    preflight = check_receipt(root, "preflight/preflight.json", "preflight receipt")
    if file_sha256(root / "pool/pool.jsonl") != pool["pool_sha256"]:
        raise ValueError("pool changed after it was frozen")
    if pool["enumeration_receipt_sha256"] != file_sha256(root / "enumeration/receipt.json"):
        raise ValueError("enumeration receipt changed after the pool was frozen")
    if frame["pool_receipt_sha256"] != file_sha256(root / "pool/receipt.json"):
        raise ValueError("pool receipt changed after the frame was frozen")
    for name, sha in frame["files"].items():
        if file_sha256(root / "frame" / name) != sha:
            raise ValueError(f"frame file changed after it was frozen: {name}")
    if not preflight.get("preflight_passed"):
        raise ValueError("preflight did not pass; do not freeze")
    if file_sha256(PACKAGE_ROOT / "Experiment65StrictWorker.lean") != EXP65_LEAN_WORKER_SHA256:
        raise ValueError("the measurement worker is not the Exp65 worker")
    if preflight.get("enumeration_worker_sha256") != file_sha256(PACKAGE_ROOT / ENUMERATE_FILE_NAME):
        raise ValueError("the enumeration worker changed after preflight")
    for key, relative in (("preparation_sha256", "environment/preparation.json"),
                          ("enumeration_receipt_sha256", "enumeration/receipt.json"),
                          ("pool_receipt_sha256", "pool/receipt.json"),
                          ("frame_receipt_sha256", "frame/frame_receipt.json")):
        if file_sha256(root / relative) != first[key]:
            raise ValueError(f"{relative} differs from the first root's")
    if frame["files"] != first["frame_files"]:
        raise ValueError("the frame differs from the first root's frame")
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
        "measurement_worker_sha256": EXP65_LEAN_WORKER_SHA256,
        "implementation_locks": implementation_locks(),
        "exp65_results": EXP65_RESULTS,
        "start_arm_results": start_arm,
        "preparation_sha256": file_sha256(root / "environment/preparation.json"),
        "checkout_map_sha256": preparation["checkout_map_sha256"],
        "repositories_verified": preparation["repositories_verified"],
        "enumeration_receipt_sha256": file_sha256(root / "enumeration/receipt.json"),
        "files_enumerated": enumeration["files_enumerated"],
        "pool_receipt_sha256": file_sha256(root / "pool/receipt.json"),
        "pool_steps": pool["pool_steps"],
        "sample_seed": SAMPLE_SEED, "quotas": QUOTAS, "strata": list(STRATA),
        "frame_receipt_sha256": file_sha256(root / "frame/frame_receipt.json"),
        "frame_files": frame["files"],
        "roots": frame["roots"],
        "roots_by_frame_and_stratum": frame["roots_by_frame_and_stratum"],
        "preflight_sha256": file_sha256(root / "preflight/preflight.json"),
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
                      "roots": value["roots"], "roots_by_frame_and_stratum": value["roots_by_frame_and_stratum"]},
                     indent=2))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--jobs", type=int, default=None, help="default and only value: the first root's")
    parser.add_argument("--lean-timeout", type=int, default=None, help="default and only value: the first root's")
    parser.add_argument("--start-results", help="the Exp65 fix1 export; default MZX/exports/" +
                        START_ARM_RESULTS["name"])
    return parser.parse_args()


if __name__ == "__main__":
    freeze(parse_args())
