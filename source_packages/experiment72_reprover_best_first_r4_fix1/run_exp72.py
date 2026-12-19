"""Run the frozen Exp72 jobs of one stage, one at a time, without retries.

Before the first job the Exp70 REPL build, the design and the package files are
checked, and a generator server is started in the generator environment
(experiment72_generator_server.py). The three policies of a root run one after
the other in the root's frozen order, each in a fresh worker process and fresh
LeanDojo sessions; they share the root's proposal files. If the generator
server has stopped between two jobs, a new one is started and its start receipt
is kept. A claim is written before a job starts; a claim without a receipt at
restart becomes a failure receipt (prior attempt interrupted) and is not run
again. Rerunning the command resumes after the last finished job.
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

from experiment72_generator_client import server_paths, start_server, stop_server
from experiment72_protocol import (
    ARTIFACT_ROOT, JOB_SCHEMA, PACKAGE_ROOT, POLICY_WORKER_OUTER_TIMEOUT_SECONDS, PROTOCOL_VERSION, VERSION,
    assert_sealed, atomic_json_dump, file_sha256, json_sha256, policy_order, read_json, read_jsonl, repl_paths, seal,
    validate_implementation_locks, validate_repl,
)

WORKER = PACKAGE_ROOT / "experiment72_policy_worker.py"


def load_design(root: Path, stage: str) -> dict[str, Any]:
    design = read_json(root / stage / "frozen/design.json")
    assert_sealed(design, f"Exp72 {stage} design")
    if design["stage"] != stage:
        raise ValueError("Exp72 stage design mismatch")
    if file_sha256(root / stage / "frozen/targets.jsonl") != design["targets_sha256"] or \
            file_sha256(root / stage / "frozen/jobs.jsonl") != design["jobs_sha256"]:
        raise ValueError("Exp72 targets or jobs changed after freezing")
    validate_implementation_locks(design["implementation_locks"])
    if design["repl_receipt_sha256"] != file_sha256(repl_paths()["receipt"]):
        raise ValueError("the Exp70 REPL receipt changed after freezing")
    validate_repl()
    return design


def failure_receipt(job: dict[str, Any], target: dict[str, Any], reason: str, output: Path, marker: Path,
                    proc: subprocess.CompletedProcess[str] | None = None) -> dict[str, Any]:
    value = seal({
        "schema": JOB_SCHEMA, "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": job["stage"],
        "job": job, "job_id": job["job_id"], "target_id": target["target_id"], "theorem_id": target["theorem_id"],
        "policy": job["policy"], "merge_key": job.get("merge_key"), "attempt_ordinal": 1,
        "retry_permitted": False, "solved": False, "proof": None, "proof_length": None, "multi_step_solved": False,
        "tactic_invocations": 0, "expansions": 0, "tactic_timeouts": 0, "session_restarts": 0, "restart_events": [],
        "expansion_rows": [], "transition_rows": [], "operational_failure": True, "coverage_evaluable": False,
        "efficiency_evaluable": False, "stop_reason": reason, "claim_sha256": file_sha256(marker),
        "worker_returncode": proc.returncode if proc is not None else None,
        "worker_stdout_tail": (proc.stdout or "")[-2000:] if proc is not None else None,
        "worker_stderr_tail": (proc.stderr or "")[-4000:] if proc is not None else None,
        "scientific_retry_count": 0, "manual_reconciliation_count": 0,
    })
    atomic_json_dump(value, output)
    return value


def run_job(root: Path, stage: str, design: dict[str, Any], job: dict[str, Any], target: dict[str, Any],
            generator_receipt: Path) -> dict[str, Any]:
    base = root / stage / "execution"
    output, marker, input_path = (base / "jobs" / f"{job['job_id']}.json", base / "claims" / f"{job['job_id']}.json",
                                  base / "inputs" / f"{job['job_id']}.json")
    if output.is_file():
        row = read_json(output)
        assert_sealed(row, f"Exp72 job {job['job_id']}")
        if row.get("job") != job:
            raise ValueError("an existing Exp72 receipt differs from its frozen job")
        return row
    if marker.is_file():
        return failure_receipt(job, target, "prior_attempt_interrupted_without_receipt", output, marker)
    paths = server_paths(root, stage)
    inp = {"version": VERSION, "protocol_version": PROTOCOL_VERSION, "artifact_root": str(root),
           "stage_design_record_sha256": design["record_sha256"], "job": job, "target": target,
           "generator_socket": str(paths["socket"]),
           "generator_receipt": str(generator_receipt.relative_to(root)),
           "generator_receipt_sha256": file_sha256(generator_receipt)}
    inp["input_identity_sha256"] = json_sha256(inp)
    atomic_json_dump(inp, input_path)
    atomic_json_dump(seal({"version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage,
                           "job_id": job["job_id"], "input_identity_sha256": inp["input_identity_sha256"],
                           "attempt_ordinal": 1}), marker)
    command = [sys.executable, str(WORKER), "--input", str(input_path), "--output", str(output)]
    process = subprocess.Popen(command, cwd=PACKAGE_ROOT, text=True, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, start_new_session=True)
    try:
        stdout, stderr = process.communicate(timeout=POLICY_WORKER_OUTER_TIMEOUT_SECONDS)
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
        stderr = (stderr or "") + f"\nouter worker timeout after {POLICY_WORKER_OUTER_TIMEOUT_SECONDS}s"
    proc = subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
    if not output.is_file():
        return failure_receipt(job, target, "worker_failed_without_receipt", output, marker, proc)
    row = read_json(output)
    assert_sealed(row, f"Exp72 job {job['job_id']}")
    return row


def progress(root: Path, stage: str, design: dict[str, Any], jobs: list[dict[str, Any]]) -> dict[str, Any]:
    rows = []
    for job in jobs:
        path = root / stage / "execution/jobs" / f"{job['job_id']}.json"
        if path.is_file():
            rows.append(read_json(path))
    value = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage, "roots": design["roots"],
        "planned_jobs": len(jobs), "completed_jobs": len(rows),
        "operational_failures": sum(r.get("operational_failure") is True for r in rows),
        "solved_jobs": sum(r.get("solved") is True for r in rows),
        "tactic_invocations": sum(int(r.get("tactic_invocations", 0)) for r in rows),
        "generator_starts": len(list((root / stage / "generator").glob("start_*.json"))),
        "complete": len(rows) == len(jobs),
    })
    atomic_json_dump(value, root / stage / "execution/progress.json")
    return value


def run(root: Path, stage: str) -> dict[str, Any]:
    design = load_design(root, stage)
    targets = {t["target_id"]: t for t in read_jsonl(root / stage / "frozen/targets.jsonl")}
    jobs = read_jsonl(root / stage / "frozen/jobs.jsonl")
    paths = server_paths(root, stage)
    pending = [j for j in jobs if not (root / stage / "execution/jobs" / f"{j['job_id']}.json").is_file()]
    server = receipt = None
    try:
        for position, target_id in enumerate(design["root_order"], start=1):
            root_jobs = sorted((j for j in jobs if j["target_id"] == target_id),
                               key=lambda j: j["policy_execution_position"])
            if [j["policy"] for j in root_jobs] != policy_order(target_id):
                raise ValueError("Exp72 frozen policy order changed")
            for job in root_jobs:
                if job in pending and (server is None or server.poll() is not None):
                    ordinal = len(list(paths["base"].glob("start_*.json"))) + 1 if paths["base"].exists() else 1
                    server, receipt = start_server(root, stage, ordinal)
                    print(f"EXP72-{stage.upper()} generator started (start {ordinal})", flush=True)
                row = run_job(root, stage, design, job, targets[target_id], receipt) if job in pending else \
                    run_job(root, stage, design, job, targets[target_id], Path("unused"))
                print(f"EXP72-{stage.upper()} root={position}/{design['roots']} policy={job['policy']} "
                      f"solved={int(row.get('solved') is True)} depth={row.get('proof_length')} "
                      f"calls={row.get('tactic_invocations')} exp={row.get('expansions')} "
                      f"stop={row.get('stop_reason')}", flush=True)
            progress(root, stage, design, jobs)
    finally:
        if server is not None:
            stop_server(server, paths["socket"])
    value = progress(root, stage, design, jobs)
    print(f"EXP72-{stage.upper()} END complete={value['complete']} failures={value['operational_failures']}", flush=True)
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--stage", required=True, choices=("pilot", "formal"))
    args = parser.parse_args()
    print(json.dumps(run(Path(args.artifact_root).resolve(), args.stage), indent=2))
