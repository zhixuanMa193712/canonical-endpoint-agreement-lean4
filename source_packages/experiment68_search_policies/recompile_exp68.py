"""Recompile every proof that an Exp68 stage found, and the authored control of every root.

A unit is one root and one tactic sequence: the authored witness of the root
(the control), or a proof found by a search. Policies that found the same
proof at the same root share one unit. The proof is written into a copy of the
source file in place of the theorem's proof (experiment68_source.py) and the
copy is compiled by itself with ``lake env lean`` from the root of the traced
mathlib4 checkout. The checkout is never modified. Compilation runs after the
search, so its time does not affect any search; it may run in parallel. A unit
with a receipt is not compiled again; an interrupted compilation is redone,
because a compilation has no budget that a second run could change.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import signal
import subprocess
import time
from pathlib import Path
from typing import Any

from experiment68_protocol import (
    ARTIFACT_ROOT, MATHLIB_REPO, PROTOCOL_VERSION, RECOMPILE_SCHEMA, RECOMPILE_TIMEOUT_SECONDS, VERSION,
    assert_sealed, atomic_json_dump, control_unit_id, file_sha256, json_sha256, proof_unit_id, read_json,
    read_jsonl, seal, validate_implementation_locks,
)
from experiment68_source import ProofLocationError, lean_verdict, replace_proof


def units_for(root: Path, stage: str) -> tuple[list[dict[str, Any]], dict[str, str]]:
    targets = {t["target_id"]: t for t in read_jsonl(root / stage / "frozen/targets.jsonl")}
    jobs = read_jsonl(root / stage / "frozen/jobs.jsonl")
    units: dict[str, dict[str, Any]] = {}
    job_units: dict[str, str] = {}
    for target_id, target in targets.items():
        unit_id = control_unit_id(target_id)
        units[unit_id] = {"unit_id": unit_id, "kind": "authored_control", "target_id": target_id,
                          "tactics": list(target["authored_witness_tactics"])}
    for job in jobs:
        row = read_json(root / stage / "execution/jobs" / f"{job['job_id']}.json")
        assert_sealed(row, f"Exp68 job {job['job_id']}")
        if row.get("job") != job:
            raise ValueError("an Exp68 receipt differs from its frozen job")
        if row.get("solved") is True and row.get("proof"):
            unit_id = proof_unit_id(job["target_id"], row["proof"])
            units.setdefault(unit_id, {"unit_id": unit_id, "kind": "search_proof", "target_id": job["target_id"],
                                       "tactics": list(row["proof"])})
            job_units[job["job_id"]] = unit_id
    return list(units.values()), job_units


def compile_file(path: Path, repo: Path) -> tuple[int | None, str, bool]:
    """(return code, stdout and stderr, timed out); on a timeout the whole process group is killed."""
    process = subprocess.Popen(["lake", "env", "lean", str(path)], cwd=repo, text=True, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, start_new_session=True)
    try:
        output, _ = process.communicate(timeout=RECOMPILE_TIMEOUT_SECONDS)
        return process.returncode, output or "", False
    except subprocess.TimeoutExpired:
        output = ""
        for sig, wait in ((signal.SIGTERM, 30), (signal.SIGKILL, None)):
            try:
                os.killpg(process.pid, sig)
            except ProcessLookupError:
                pass
            try:
                output, _ = process.communicate(timeout=wait)
                break
            except subprocess.TimeoutExpired:
                continue
        return None, (output or "") + f"\ncompile timeout after {RECOMPILE_TIMEOUT_SECONDS}s", True


def compile_unit(root: Path, stage: str, unit: dict[str, Any], target: dict[str, Any], repo: Path) -> dict[str, Any]:
    out_dir = root / stage / "recompile"
    receipt = out_dir / "units" / f"{unit['unit_id']}.json"
    if receipt.is_file():
        value = read_json(receipt)
        assert_sealed(value, f"Exp68 recompile {unit['unit_id']}")
        return value
    source = repo / target["file_path"]
    value: dict[str, Any] = {
        "schema": RECOMPILE_SCHEMA, "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage,
        **unit, "set": target["set"], "stratum": target["stratum"], "full_name": target["full_name"],
        "file_path": target["file_path"], "source_sha256": file_sha256(source),
    }
    try:
        text = source.read_text(encoding="utf-8")
        new = replace_proof(text, target["benchmark_start"], target["benchmark_end"], unit["tactics"],
                            target["full_name"])
    except ProofLocationError as error:
        value.update({"status": "proof_location_failed", "error": str(error), "verified": False})
        atomic_json_dump(seal(value), receipt)
        return value
    modified = out_dir / "files" / f"{unit['unit_id']}.lean"
    modified.parent.mkdir(parents=True, exist_ok=True)
    modified.write_text(new, encoding="utf-8")
    started = time.monotonic()
    returncode, output, timed_out = compile_file(modified, repo)
    elapsed = time.monotonic() - started
    output_sha = json_sha256(output)
    store = out_dir / "outputs" / f"{output_sha}.txt"
    store.parent.mkdir(parents=True, exist_ok=True)
    if not store.exists():
        store.write_text(output, encoding="utf-8")
    verdict = lean_verdict(returncode, output, target["full_name"])
    value.update({"status": "timeout" if timed_out else "compiled", "modified_file_sha256": file_sha256(modified),
                  "returncode": returncode, "timed_out": timed_out, "elapsed_seconds_descriptive": elapsed,
                  "output_sha256": output_sha, "verdict": verdict,
                  "verified": bool(verdict["verified"]) and not timed_out})
    atomic_json_dump(seal(value), receipt)
    return value


def run(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    stage = args.stage
    design = read_json(root / stage / "frozen/design.json")
    assert_sealed(design, f"Exp68 {stage} design")
    validate_implementation_locks(design["implementation_locks"])
    progress = read_json(root / stage / "execution/progress.json")
    if progress.get("complete") is not True:
        raise ValueError(f"the Exp68 {stage} search is not complete")
    repo = Path(MATHLIB_REPO).expanduser().resolve()
    targets = {t["target_id"]: t for t in read_jsonl(root / stage / "frozen/targets.jsonl")}
    units, job_units = units_for(root, stage)
    atomic_json_dump(seal({"version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage,
                           "job_units": job_units, "units": len(units)}), root / stage / "recompile/job_units.json")
    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = [pool.submit(compile_unit, root, stage, u, targets[u["target_id"]], repo) for u in units]
        for future in concurrent.futures.as_completed(futures):
            row = future.result()
            done += 1
            print(f"EXP68-RECOMPILE {stage} {done}/{len(units)} {row['kind']} {row['target_id']} "
                  f"verified={row['verified']} status={row['status']}", flush=True)
    rows = [read_json(root / stage / "recompile/units" / f"{u['unit_id']}.json") for u in units]
    value = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage, "complete": len(rows) == len(units),
        "units": len(units), "controls": sum(r["kind"] == "authored_control" for r in rows),
        "controls_verified": sum(r["kind"] == "authored_control" and r["verified"] for r in rows),
        "search_proofs": sum(r["kind"] == "search_proof" for r in rows),
        "search_proofs_verified": sum(r["kind"] == "search_proof" and r["verified"] for r in rows),
        "job_units_sha256": file_sha256(root / stage / "recompile/job_units.json"),
    })
    atomic_json_dump(value, root / stage / "recompile/summary.json")
    print(json.dumps({k: value[k] for k in ("stage", "complete", "units", "controls", "controls_verified",
                                            "search_proofs", "search_proofs_verified")}, indent=2))
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--stage", required=True, choices=("pilot", "formal"))
    parser.add_argument("--jobs", type=int, default=4)
    run(parser.parse_args())
