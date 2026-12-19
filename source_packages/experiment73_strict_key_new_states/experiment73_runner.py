"""Execute a list of Exp73 jobs (the runner of Exp69) in parallel: one fresh Lean process per job, one attempt.

A claim is written before a job starts. A claim without a row at restart was interrupted; it is
recorded as interrupted and not run again under the same freeze. A Lean process killed by a
signal (for example by the out-of-memory killer) produced no outcome; such a job runs once more
after the parallel pass, with no other job running, and its first row is kept. Timeouts and
every other outcome are final. Rerunning resumes the remaining jobs.
"""
from __future__ import annotations

import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from experiment73_protocol import (
    KILLED_RETURN_CODES, PACKAGE_ROOT, atomic_json_dump, exclusive_create_json, json_sha256, read_json,
)

LOCK = threading.Lock()


def job_paths(base: Path, job_id: str) -> dict[str, Path]:
    return {name: base / name / f"{job_id}.json"
            for name in ("inputs", "claims", "rows", "interrupted", "attempt1", "retry_claims")}


def invoke(p: dict[str, Path], timeout: int) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(PACKAGE_ROOT / "experiment73_worker.py"), "--input", str(p["inputs"]),
                           "--output", str(p["rows"]), "--timeout", str(timeout)],
                          cwd=PACKAGE_ROOT, text=True, capture_output=True, timeout=timeout + 900)


def killed(row: dict[str, Any]) -> bool:
    process = row.get("process") or {}
    code = process.get("returncode")
    return (row.get("error_type") == "lean_process_failure" and process.get("timeout") is not True
            and code is not None and (code < 0 or code in KILLED_RETURN_CODES))


def execute(base: Path, job: dict[str, Any], inp: dict[str, Any], timeout: int) -> str:
    p = job_paths(base, job["job_id"])
    atomic_json_dump(inp, p["inputs"])
    exclusive_create_json(p["claims"], {"job_id": job["job_id"], "input_sha256": json_sha256(inp),
                                        "attempts_permitted": 1, "claimed_at": time.strftime("%Y-%m-%dT%H:%M:%S")})
    try:
        proc = invoke(p, timeout)
        stderr = proc.stderr
    except subprocess.TimeoutExpired as exc:
        stderr = str(exc)
    if not p["rows"].is_file():
        exclusive_create_json(p["interrupted"], {"job_id": job["job_id"], "reason": "worker_wrote_no_row",
                                                 "stderr_tail": (stderr or "")[-4000:]})
        return "no_row"
    row = read_json(p["rows"])
    return "complete" if row.get("complete") else str(row.get("error_type"))


def retry(base: Path, job: dict[str, Any], timeout: int) -> str:
    p = job_paths(base, job["job_id"])
    first = read_json(p["rows"])
    exclusive_create_json(p["retry_claims"], {"job_id": job["job_id"], "reason": "lean process killed by a signal",
                                              "first_returncode": (first.get("process") or {}).get("returncode"),
                                              "first_row_sha256": first.get("record_sha256"), "attempt": 2})
    p["attempt1"].parent.mkdir(parents=True, exist_ok=True)
    p["rows"].replace(p["attempt1"])
    proc = invoke(p, timeout)
    if not p["rows"].is_file():
        exclusive_create_json(p["interrupted"], {"job_id": job["job_id"], "reason": "retry_wrote_no_row",
                                                 "stderr_tail": proc.stderr[-4000:]})
        return "retry_no_row"
    return "retry_" + ("complete" if read_json(p["rows"]).get("complete") else "incomplete")


def run_jobs(base: Path, jobs: list[dict[str, Any]], make_input, parallel: int, timeout: int, log_path: Path,
             label: str) -> dict[str, Any]:
    """Run every job without a row or claim; `make_input(job)` builds the worker input."""
    log_path.parent.mkdir(parents=True, exist_ok=True)

    def log(line: str) -> None:
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
        with LOCK:
            with log_path.open("a", encoding="utf-8") as handle:
                handle.write(f"{stamp} {line}\n")
            print(f"{stamp} {line}", flush=True)

    todo, interrupted = [], 0
    for job in jobs:
        p = job_paths(base, job["job_id"])
        if p["rows"].is_file() or p["interrupted"].is_file():
            continue
        if p["claims"].is_file():
            exclusive_create_json(p["interrupted"], {"job_id": job["job_id"], "reason": "claim_without_row"})
            interrupted += 1
            log(f"{label} INTERRUPTED {job['job_id']} (claim without row)")
            continue
        todo.append(job)
    log(f"{label} START jobs={len(jobs)} todo={len(todo)} parallel={parallel}")
    done = 0
    with ThreadPoolExecutor(max_workers=max(1, parallel)) as pool:
        futures = {pool.submit(execute, base, job, make_input(job), timeout): job for job in todo}
        for future in as_completed(futures):
            done += 1
            job = futures[future]
            try:
                status = future.result()
            except Exception as exc:  # recorded; the claim stays and the job is not rerun
                status = f"runner_error {exc!r}"[:300]
            log(f"{label} {done}/{len(todo)} {job['job_id']} {job.get('root_id', '')} {status}")
    to_retry = []
    for job in jobs:
        p = job_paths(base, job["job_id"])
        if p["rows"].is_file() and not p["retry_claims"].is_file() and killed(read_json(p["rows"])):
            to_retry.append(job)
    for index, job in enumerate(to_retry, start=1):
        log(f"{label} RETRY {index}/{len(to_retry)} {job['job_id']} {retry(base, job, timeout)}")
    rows = sum(job_paths(base, j["job_id"])["rows"].is_file() for j in jobs)
    complete = sum(job_paths(base, j["job_id"])["rows"].is_file()
                   and read_json(job_paths(base, j["job_id"])["rows"]).get("complete") is True for j in jobs)
    missing = sum(job_paths(base, j["job_id"])["interrupted"].is_file()
                  and not job_paths(base, j["job_id"])["rows"].is_file() for j in jobs)
    value = {"jobs": len(jobs), "rows": rows, "complete_rows": complete, "interrupted_without_row": missing,
             "interrupted_this_run": interrupted, "killed_retried": len(to_retry),
             "remaining": len(jobs) - rows - missing}
    log(f"{label} END rows={rows} complete={complete} remaining={value['remaining']}")
    return value
