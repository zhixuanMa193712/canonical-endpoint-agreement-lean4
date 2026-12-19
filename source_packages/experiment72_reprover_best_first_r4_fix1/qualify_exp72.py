"""Walk the ranked Exp72 candidates in order and qualify them until 8 pilot and 400 formal roots qualify.

Each candidate runs in a fresh worker process and LeanDojo session
(experiment72_qualify_worker.py). A candidate whose attempt fails operationally
(the session does not open in time, the worker dies) is tried once more; then
it is left out and the walk goes on. The first 8 qualified candidates in rank
order are the pilot roots, the next 400 the formal roots. A claim is written
before an attempt; a claim without a receipt at restart counts as an
operational failure of that attempt. Rerunning resumes. The targets and the
summary are written once, when the walk is complete, and never overwritten.
No tactic runs and the generator is not used.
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

from experiment72_protocol import (
    ARTIFACT_ROOT, PACKAGE_ROOT, PROTOCOL_VERSION, QUALIFY_OUTER_TIMEOUT_SECONDS, QUALIFY_SCHEMA, ROOTS, VERSION,
    assert_sealed, atomic_json_dump, atomic_jsonl_dump, file_sha256, json_sha256, read_json, read_jsonl, repl_paths,
    seal, validate_repl,
)

WORKER = PACKAGE_ROOT / "experiment72_qualify_worker.py"
MAX_ATTEMPTS = 2


def failure(row: dict[str, Any], attempt: int, reason: str, output: Path, claim: Path,
            proc: subprocess.CompletedProcess[str] | None = None) -> dict[str, Any]:
    value = seal({
        "schema": QUALIFY_SCHEMA, "version": VERSION, "protocol_version": PROTOCOL_VERSION,
        "target_id": row["target_id"], "theorem_id": row["theorem_id"], "rank": row["rank"],
        "candidate_record_sha256": row["record_sha256"], "attempt_ordinal": attempt, "qualified": False,
        "reason": reason, "operational_failure": True, "tactics_executed": 0, "generator_used": False,
        "claim_sha256": file_sha256(claim),
        "worker_returncode": proc.returncode if proc is not None else None,
        "worker_stderr_tail": (proc.stderr or "")[-4000:] if proc is not None else None,
    })
    atomic_json_dump(value, output)
    return value


def attempt(root: Path, row: dict[str, Any], number: int) -> dict[str, Any]:
    base = root / "qualification"
    name = f"{row['target_id']}_attempt{number}.json"
    output, claim, input_path = base / "receipts" / name, base / "claims" / name, base / "inputs" / name
    if output.is_file():
        value = read_json(output)
        assert_sealed(value, f"Exp72 qualification {name}")
        if value.get("candidate_record_sha256") != row["record_sha256"]:
            raise ValueError("an Exp72 qualification receipt belongs to another candidate record")
        return value
    if claim.is_file():
        return failure(row, number, "prior_attempt_interrupted_without_receipt", output, claim)
    inp = {"version": VERSION, "protocol_version": PROTOCOL_VERSION, "artifact_root": str(root),
           "attempt_ordinal": number, "candidate": row}
    inp["input_identity_sha256"] = json_sha256(inp)
    atomic_json_dump(inp, input_path)
    atomic_json_dump(seal({"version": VERSION, "target_id": row["target_id"], "attempt_ordinal": number,
                           "input_identity_sha256": inp["input_identity_sha256"]}), claim)
    command = [sys.executable, str(WORKER), "--input", str(input_path), "--output", str(output)]
    process = subprocess.Popen(command, cwd=PACKAGE_ROOT, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               start_new_session=True)
    try:
        stdout, stderr = process.communicate(timeout=QUALIFY_OUTER_TIMEOUT_SECONDS)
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
        return failure(row, number, "worker_failed_without_receipt", output, claim, proc)
    value = read_json(output)
    assert_sealed(value, f"Exp72 qualification {name}")
    return value


def target_from(row: dict[str, Any], receipt: dict[str, Any], receipt_path: Path, root: Path, stage: str,
                position: int) -> dict[str, Any]:
    value = {k: v for k, v in row.items() if k not in ("record_sha256", "selection_key")}
    value.update({
        "stage": stage, "stage_position": position, "selection_key": row["selection_key"],
        "candidate_record_sha256": row["record_sha256"],
        "qualification_receipt": str(receipt_path.relative_to(root)),
        "qualification_receipt_sha256": file_sha256(receipt_path),
        "initial_text_key": receipt["initial_text_key"], "initial_struct_key": receipt["initial_struct_key"],
        "initial_both_key": receipt["initial_both_key"], "initial_state_sha256": receipt["initial_state_sha256"],
        "initial_state_utf8_bytes": receipt["initial_state_utf8_bytes"],
        "model_input_would_be_truncated": receipt["model_input_would_be_truncated"],
    })
    return seal(value)


def run(root: Path) -> dict[str, Any]:
    summary_path = root / "qualification/summary.json"
    if summary_path.exists():
        value = read_json(summary_path)
        assert_sealed(value, "Exp72 qualification summary")
        print(json.dumps({k: value[k] for k in ("walked", "qualified", "left_out_counts")}, indent=2))
        return value
    frame = read_json(root / "frame/receipt.json")
    assert_sealed(frame, "Exp72 frame receipt")
    if file_sha256(root / "frame/ranked.jsonl") != frame["ranked_sha256"]:
        raise ValueError("the Exp72 ranked candidates changed")
    if any((root / stage / "frozen/design.json").exists() for stage in ROOTS):
        raise ValueError("an Exp72 stage is already frozen")
    repl = validate_repl()
    ranked = read_jsonl(root / "frame/ranked.jsonl")
    needed = ROOTS["pilot"] + ROOTS["formal"]
    qualified: list[tuple[dict[str, Any], dict[str, Any], Path]] = []
    left_out: list[dict[str, Any]] = []
    walked = 0
    for row in ranked:
        if len(qualified) == needed:
            break
        assert_sealed(row, f"Exp72 candidate {row['target_id']}")
        walked += 1
        receipt: dict[str, Any] = {}
        for number in range(1, MAX_ATTEMPTS + 1):
            receipt = attempt(root, row, number)
            if receipt.get("operational_failure") is not True:
                break
        path = root / "qualification/receipts" / f"{row['target_id']}_attempt{receipt['attempt_ordinal']}.json"
        print(f"EXP72-QUALIFY rank={row['rank']} qualified={int(receipt['qualified'] is True)} "
              f"have={len(qualified) + int(receipt['qualified'] is True)}/{needed} reason={receipt.get('reason')}",
              flush=True)
        if receipt.get("qualified") is True:
            qualified.append((row, receipt, path))
        else:
            left_out.append({"target_id": row["target_id"], "rank": row["rank"], "reason": receipt.get("reason"),
                             "attempts": receipt["attempt_ordinal"]})
    if len(qualified) < needed:
        raise ValueError(f"only {len(qualified)} of {needed} roots qualified among {len(ranked)} ranked candidates")
    stages = {"pilot": qualified[:ROOTS["pilot"]], "formal": qualified[ROOTS["pilot"]:]}
    files = {}
    for stage, rows in stages.items():
        out = root / f"qualification/targets_{stage}.jsonl"
        if out.exists():
            raise FileExistsError(out)
        atomic_jsonl_dump([target_from(r, q, p, root, stage, i + 1) for i, (r, q, p) in enumerate(rows)], out)
        files[f"targets_{stage}_sha256"] = file_sha256(out)
    counts: dict[str, int] = {}
    for item in left_out:
        counts[str(item["reason"])] = counts.get(str(item["reason"]), 0) + 1
    value = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION,
        "frame_receipt_sha256": file_sha256(root / "frame/receipt.json"),
        "repl_receipt_sha256": file_sha256(repl_paths()["receipt"]), "repl_record_sha256": repl["record_sha256"],
        "walked": walked, "qualified": len(qualified), "left_out": left_out, "left_out_counts": counts,
        "roots": {stage: len(rows) for stage, rows in stages.items()},
        "truncated_model_inputs_at_roots": {stage: sum(q["model_input_would_be_truncated"] for _, q, _ in rows)
                                            for stage, rows in stages.items()},
        **files, "tactics_executed": 0, "generator_used": False,
    })
    atomic_json_dump(value, summary_path)
    print(json.dumps({k: value[k] for k in ("walked", "qualified", "left_out_counts", "roots")}, indent=2))
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    args = parser.parse_args()
    run(Path(args.artifact_root).resolve())
