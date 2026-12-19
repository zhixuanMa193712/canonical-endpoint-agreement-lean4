"""Requalify the roots of one Exp71 stage: replay every authored proof once, one root at a time.

Each root runs in a fresh worker process (experiment71_requalify_worker.py)
and a fresh LeanDojo session. A root whose attempt fails operationally (the
session does not open, the worker dies) is tried once more; a root whose replay
differs from the Exp68 replay is not. A claim is written before an attempt; a
claim without a receipt at restart counts as an operational failure of that
attempt. Rerunning the command resumes.

When every root has a final receipt, the command writes the requalified targets
(the frame targets of the qualified roots, in frame order, with the both keys of
the authored path and the map from both key to next authored step) and a sealed
summary that lists the roots left out and why. These files are never
overwritten. No search policy runs before the freeze.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any

from experiment71_protocol import (
    ARTIFACT_ROOT, PACKAGE_ROOT, PROTOCOL_VERSION, REQUALIFY_OUTER_TIMEOUT_SECONDS, REQUALIFY_SCHEMA, VERSION,
    assert_sealed, atomic_json_dump, atomic_jsonl_dump, file_sha256, json_sha256, read_json, read_jsonl, repl_paths,
    seal, validate_repl,
)

WORKER = PACKAGE_ROOT / "experiment71_requalify_worker.py"
MAX_ATTEMPTS = 2


def failure(target: dict[str, Any], stage: str, attempt: int, reason: str, output: Path, claim: Path,
            proc: subprocess.CompletedProcess[str] | None = None) -> dict[str, Any]:
    value = seal({
        "schema": REQUALIFY_SCHEMA, "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage,
        "target_id": target["target_id"], "theorem_id": target["theorem_id"],
        "target_record_sha256": target["record_sha256"], "attempt_ordinal": attempt, "qualified": False,
        "reason": reason, "operational_failure": True, "steps": [], "live_witness_next_tactic_by_both": None,
        "search_policies_executed": 0, "claim_sha256": file_sha256(claim),
        "worker_returncode": proc.returncode if proc is not None else None,
        "worker_stderr_tail": (proc.stderr or "")[-4000:] if proc is not None else None,
    })
    atomic_json_dump(value, output)
    return value


def attempt(root: Path, stage: str, target: dict[str, Any], number: int) -> dict[str, Any]:
    base = root / "requalification" / stage
    name = f"{target['target_id']}_attempt{number}.json"
    output, claim, input_path = base / "receipts" / name, base / "claims" / name, base / "inputs" / name
    if output.is_file():
        row = read_json(output)
        assert_sealed(row, f"Exp71 requalification {name}")
        if row.get("target_record_sha256") != target["record_sha256"]:
            raise ValueError("an Exp71 requalification receipt belongs to another target record")
        return row
    if claim.is_file():
        return failure(target, stage, number, "prior_attempt_interrupted_without_receipt", output, claim)
    inp = {"version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage, "artifact_root": str(root),
           "attempt_ordinal": number, "target": target}
    inp["input_identity_sha256"] = json_sha256(inp)
    atomic_json_dump(inp, input_path)
    atomic_json_dump(seal({"version": VERSION, "stage": stage, "target_id": target["target_id"],
                           "attempt_ordinal": number, "input_identity_sha256": inp["input_identity_sha256"]}), claim)
    command = [sys.executable, str(WORKER), "--input", str(input_path), "--output", str(output)]
    process = subprocess.Popen(command, cwd=PACKAGE_ROOT, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               start_new_session=True)
    try:
        stdout, stderr = process.communicate(timeout=REQUALIFY_OUTER_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        stdout, stderr = "", ""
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
    proc = subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
    if not output.is_file():
        return failure(target, stage, number, "worker_failed_without_receipt", output, claim, proc)
    row = read_json(output)
    assert_sealed(row, f"Exp71 requalification {name}")
    return row


def final_receipt(root: Path, stage: str, target: dict[str, Any]) -> dict[str, Any]:
    row: dict[str, Any] = {}
    for number in range(1, MAX_ATTEMPTS + 1):
        row = attempt(root, stage, target, number)
        if row.get("operational_failure") is not True:
            break
    return row


def requalified_target(target: dict[str, Any], receipt: dict[str, Any], receipt_path: Path) -> dict[str, Any]:
    value = {k: v for k, v in target.items() if k != "record_sha256"}
    value.update({
        "frame_target_record_sha256": target["record_sha256"],
        "requalification_receipt": str(receipt_path.relative_to(receipt_path.parents[3])),
        "requalification_receipt_sha256": file_sha256(receipt_path),
        "live_initial_struct_key": receipt["initial_struct_key"], "live_initial_both_key": receipt["initial_both_key"],
        "live_witness_keys": [{"step_index": s["step_index"], "tactic": s["tactic"], "before": s["before"],
                               "after": s.get("after")} for s in receipt["steps"]],
        "live_witness_next_tactic_by_both": receipt["live_witness_next_tactic_by_both"],
        "live_witness_both_map_sha256": json_sha256(receipt["live_witness_next_tactic_by_both"]),
        "witness_recognized_by": "both",
    })
    return seal(value)


def run(root: Path, stage: str) -> dict[str, Any]:
    summary_path = root / "requalification" / stage / "summary.json"
    if summary_path.exists():
        value = read_json(summary_path)
        assert_sealed(value, f"Exp71 {stage} requalification summary")
        print(json.dumps({k: value[k] for k in ("stage", "roots", "qualified", "excluded")}, indent=2))
        return value
    frame = read_json(root / "frame/receipt.json")
    assert_sealed(frame, "Exp71 frame receipt")
    targets_path = root / f"frame/targets_{stage}.jsonl"
    if file_sha256(targets_path) != frame[f"targets_{stage}_sha256"]:
        raise ValueError("Exp71 frame targets changed after the frame was built")
    if (root / stage / "frozen/design.json").exists():
        raise ValueError(f"the Exp71 {stage} stage is already frozen")
    repl = validate_repl()
    targets = read_jsonl(targets_path)
    rows, out, excluded = [], [], []
    for position, target in enumerate(targets, start=1):
        row = final_receipt(root, stage, target)
        rows.append(row)
        path = root / "requalification" / stage / "receipts" / f"{target['target_id']}_attempt{row['attempt_ordinal']}.json"
        print(f"EXP71-REQUALIFY {stage} {position}/{len(targets)} {target['target_id']} "
              f"qualified={int(row['qualified'] is True)} reason={row.get('reason')}", flush=True)
        if row.get("qualified") is True:
            out.append(requalified_target(target, row, path))
        else:
            excluded.append({"target_id": target["target_id"], "set": target["set"], "stratum": target["stratum"],
                             "reason": row.get("reason"), "operational_failure": row.get("operational_failure"),
                             "attempts": row["attempt_ordinal"]})
    out_path = root / "requalification" / stage / "targets.jsonl"
    if out_path.exists():
        raise FileExistsError(out_path)
    atomic_jsonl_dump(out, out_path)
    value = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage,
        "frame_receipt_sha256": file_sha256(root / "frame/receipt.json"),
        "repl_receipt_sha256": file_sha256(repl_paths()["receipt"]), "repl_record_sha256": repl["record_sha256"],
        "roots": len(targets), "qualified": len(out), "excluded": excluded,
        "attempts": sum(int(r["attempt_ordinal"]) for r in rows),
        "witness_both_key_collisions": sum(int(r.get("witness_both_key_collisions") or 0) for r in rows),
        "roots_whose_witness_path_has_a_text_group_split_by_structure": sum(
            int(r.get("witness_text_groups_split_by_structure") or 0) > 0 for r in rows),
        "targets_sha256": file_sha256(out_path),
        "search_policies_executed": 0,
    })
    atomic_json_dump(value, summary_path)
    print(json.dumps({k: value[k] for k in ("stage", "roots", "qualified", "excluded")}, indent=2))
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--stage", required=True, choices=("pilot", "formal"))
    args = parser.parse_args()
    run(Path(args.artifact_root).resolve(), args.stage)
