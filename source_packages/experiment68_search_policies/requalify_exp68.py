"""Replay the Exp62 qualification of every Exp68 root and compare it with Exp62.

Each root runs once, in its own worker process, with a claim written before it
starts; a claim without a receipt at restart is recorded as interrupted. A
root is eligible when its replay passes qualification and agrees with its
Exp62 receipt in the initial state key, every candidate result at the root and
every step of the witness replay. A root that is not eligible is excluded and
listed; it is not replaced. No search policy runs here.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any

from experiment68_protocol import (
    ARTIFACT_ROOT, PACKAGE_ROOT, PROTOCOL_VERSION, QUALIFICATION_SCHEMA, QUALIFICATION_TIMEOUT_SECONDS, VERSION,
    assert_sealed, atomic_json_dump, file_sha256, read_json, read_jsonl, seal,
)

WORKER = PACKAGE_ROOT / "experiment68_qualification_worker.py"


def replay_projection(receipt: dict[str, Any]) -> dict[str, Any]:
    """The parts of a qualification receipt that a replay must reproduce."""
    return {
        "initial_endpoint_key": receipt.get("initial_endpoint_key"),
        "initial_recorded_text48_exact": receipt.get("initial_recorded_text48_exact"),
        "root_candidate_rows": [[r.get("tactic"), r.get("kind"), r.get("terminal"), r.get("endpoint_key")]
                                for r in receipt.get("root_candidate_rows") or []],
        "live_witness_steps": [[s.get("step_index"), s.get("tactic"), s.get("kind"), s.get("terminal"),
                                s.get("before_endpoint_key"), s.get("after_endpoint_key")]
                               for s in receipt.get("live_witness_steps") or []],
        "qualification_gate": receipt.get("qualification_gate"),
    }


def compare(new: dict[str, Any], old: dict[str, Any]) -> list[str]:
    a, b = replay_projection(new), replay_projection(old)
    return [key for key in a if a[key] != b[key]]


def run_one(root: Path, target: dict[str, Any]) -> dict[str, Any]:
    target_id = target["target_id"]
    output = root / "requalification/receipts" / f"{target_id}.json"
    marker = root / "requalification/claims" / f"{target_id}.json"
    target_path = root / "requalification/targets" / f"{target_id}.json"
    if output.is_file():
        value = read_json(output)
        assert_sealed(value, f"requalification {target_id}")
        return value
    base = {"schema": QUALIFICATION_SCHEMA, "version": VERSION, "protocol_version": PROTOCOL_VERSION,
            "target_id": target_id, "set": target["set"], "stratum": target["stratum"],
            "theorem_id": target["theorem_id"], "target_record_sha256": target["record_sha256"],
            "attempt_ordinal": 1, "retry_permitted": False, "qualification_gate": False, "operational_failure": True}
    if marker.is_file():
        value = seal(dict(base, first_failed_gate="prior_attempt_interrupted_without_receipt",
                          claim_sha256=file_sha256(marker)))
        atomic_json_dump(value, output)
        return value
    atomic_json_dump(target, target_path)
    atomic_json_dump(seal({"version": VERSION, "protocol_version": PROTOCOL_VERSION, "target_id": target_id,
                           "target_record_sha256": target["record_sha256"], "attempt_ordinal": 1}), marker)
    command = [sys.executable, str(WORKER), "--target", str(target_path), "--output", str(output)]
    process = subprocess.Popen(command, cwd=PACKAGE_ROOT, text=True, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, start_new_session=True)
    try:
        stdout, stderr = process.communicate(timeout=QUALIFICATION_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        for sig, wait in ((signal.SIGTERM, 30), (signal.SIGKILL, None)):
            try:
                os.killpg(process.pid, sig)
            except ProcessLookupError:
                pass
            try:
                stdout, stderr = process.communicate(timeout=wait)
                break
            except subprocess.TimeoutExpired:
                continue
    if not output.is_file():
        value = seal(dict(base, first_failed_gate="worker_failed_without_receipt",
                          worker_returncode=process.returncode, worker_stderr_tail=(stderr or "")[-4000:]))
        atomic_json_dump(value, output)
    value = read_json(output)
    assert_sealed(value, f"requalification {target_id}")
    return value


def summarize(root: Path, targets: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    eligible: dict[str, list[str]] = {}
    excluded: list[dict[str, Any]] = []
    complete = True
    for stage, rows in targets.items():
        eligible[stage] = []
        for target in rows:
            path = root / "requalification/receipts" / f"{target['target_id']}.json"
            if not path.is_file():
                complete = False
                continue
            new = read_json(path)
            assert_sealed(new, f"requalification {target['target_id']}")
            old = read_json(root / "frame/exp62_receipts" / f"{target['target_id']}.json")
            differences = compare(new, old)
            if new.get("qualification_gate") is True and not differences:
                eligible[stage].append(target["target_id"])
            else:
                excluded.append({"stage": stage, "target_id": target["target_id"], "set": target["set"],
                                 "stratum": target["stratum"], "qualification_gate": new.get("qualification_gate"),
                                 "operational_failure": new.get("operational_failure"),
                                 "differs_from_exp62_in": differences})
    value = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION, "complete": complete,
        "frame_receipt_sha256": file_sha256(root / "frame/receipt.json"),
        "roots": {stage: len(rows) for stage, rows in targets.items()},
        "eligible": eligible, "eligible_counts": {stage: len(ids) for stage, ids in eligible.items()},
        "excluded": excluded, "search_policies_executed": 0,
    })
    atomic_json_dump(value, root / "requalification/summary.json")
    return value


def run(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    frame = read_json(root / "frame/receipt.json")
    assert_sealed(frame, "Exp68 frame receipt")
    targets = {"pilot": read_jsonl(root / "frame/targets_pilot.jsonl"),
               "formal": read_jsonl(root / "frame/targets_formal.jsonl")}
    if (file_sha256(root / "frame/targets_pilot.jsonl"), file_sha256(root / "frame/targets_formal.jsonl")) != (
            frame["targets_pilot_sha256"], frame["targets_formal_sha256"]):
        raise ValueError("Exp68 targets changed after the frame was built")
    queue = targets["pilot"] + targets["formal"]
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        for done, value in enumerate(pool.map(lambda t: run_one(root, t), queue), start=1):
            print(f"EXP68-REQUALIFY {done}/{len(queue)} {value['set']} {value['target_id']} "
                  f"gate={value.get('qualification_gate')} failure={value.get('operational_failure')}", flush=True)
    value = summarize(root, targets)
    print(json.dumps({k: value[k] for k in ("complete", "roots", "eligible_counts")} | {
        "excluded": [(e["target_id"], e["differs_from_exp62_in"]) for e in value["excluded"]]}, indent=2))
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--workers", type=int, default=2)
    run(parser.parse_args())
