"""Execute the frozen Exp65 frame: one fresh Lean process per root.

A claim is written before a root starts. A root whose claim exists without a
row was interrupted; it is recorded as interrupted and is not retried under
the same protocol. Re-running this command resumes the remaining roots.

Operational rule (frozen with the protocol): a Lean process killed by a signal
(for example by the out-of-memory killer) produced no outcome. Such a root is
executed once more, after the parallel pass, with no other root running. The
first row is kept under execution/attempt1. Timeouts and every other outcome
are final.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from experiment65_protocol import (
    ARTIFACT_ROOT, PACKAGE_ROOT, PROTOCOL_VERSION, assert_sealed, atomic_json_dump,
    exclusive_create_json, file_sha256, json_sha256, read_json, safe_slug, seal, validate_locks,
)

LOCK = threading.Lock()


KILLED_RETURN_CODES = {137, 139, 134}


def paths(root: Path, frame_root: dict[str, Any]) -> dict[str, Path]:
    tail = Path(frame_root["frame"]) / safe_slug(frame_root["slug"]) / f"{frame_root['rid']}.json"
    return {name: root / "execution" / name / tail
            for name in ("inputs", "claims", "rows", "interrupted", "attempt1", "retry_claims")}


def killed_by_signal(row: dict[str, Any]) -> bool:
    process = row.get("process") or {}
    code = process.get("returncode")
    return (row.get("error_type") == "lean_process_failure" and process.get("timeout") is not True
            and code is not None and (code < 0 or code in KILLED_RETURN_CODES))


def retry_killed(root: Path, protocol_sha: str, frame_root: dict[str, Any], project: str,
                 timeout: int) -> str:
    p = paths(root, frame_root)
    first = read_json(p["rows"])
    exclusive_create_json(p["retry_claims"], {
        "root_id": frame_root["root_id"], "reason": "lean process killed by a signal",
        "first_returncode": (first.get("process") or {}).get("returncode"),
        "first_row_sha256": first.get("record_sha256"), "attempt": 2})
    p["attempt1"].parent.mkdir(parents=True, exist_ok=True)
    p["rows"].replace(p["attempt1"])
    proc = subprocess.run([sys.executable, str(PACKAGE_ROOT / "experiment65_worker.py"),
                           "--input", str(p["inputs"]), "--output", str(p["rows"]),
                           "--generated-dir", str(root / "generated"), "--timeout", str(timeout)],
                          cwd=PACKAGE_ROOT, text=True, capture_output=True, timeout=timeout + 600)
    if not p["rows"].is_file():
        exclusive_create_json(p["interrupted"], {"root_id": frame_root["root_id"],
                                                 "reason": "retry_wrote_no_row",
                                                 "stderr_tail": proc.stderr[-4000:]})
        return "retry_no_row"
    row = read_json(p["rows"])
    return "retry_worker_ok" if row.get("worker_ok") else "retry_lenient_unevaluable"


def load_protocol(root: Path) -> dict[str, Any]:
    protocol = read_json(root / "frozen/protocol.json")
    assert_sealed(protocol, "Exp65 protocol")
    validate_locks(protocol)
    for name, sha in protocol["frame_files"].items():
        if file_sha256(root / "frame" / name) != sha:
            raise ValueError(f"frame file changed after freeze: {name}")
    if file_sha256(root / "environment/preparation.json") != protocol["preparation_sha256"]:
        raise ValueError("preparation receipt changed after freeze")
    return protocol


def log(root: Path, line: str) -> None:
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    with LOCK:
        (root / "logs").mkdir(parents=True, exist_ok=True)
        with (root / "logs/run.log").open("a", encoding="utf-8") as handle:
            handle.write(f"{stamp} {line}\n")
    print(f"{stamp} {line}", flush=True)


def execute(root: Path, protocol_sha: str, frame_root: dict[str, Any], project: str | None,
            timeout: int) -> str:
    p = paths(root, frame_root)
    if project is None:
        exclusive_create_json(p["interrupted"], {"root_id": frame_root["root_id"],
                                                 "reason": "repository_not_prepared"})
        return "not_prepared"
    inp = dict(frame_root, artifact_root=str(root), project=project, config_sha256=protocol_sha)
    atomic_json_dump(inp, p["inputs"])
    exclusive_create_json(p["claims"], {
        "root_id": frame_root["root_id"], "protocol_sha256": protocol_sha,
        "input_sha256": json_sha256(inp), "attempts_permitted": 1, "retry_permitted": False,
        "claimed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    })
    proc = subprocess.run([sys.executable, str(PACKAGE_ROOT / "experiment65_worker.py"),
                           "--input", str(p["inputs"]), "--output", str(p["rows"]),
                           "--generated-dir", str(root / "generated"), "--timeout", str(timeout)],
                          cwd=PACKAGE_ROOT, text=True, capture_output=True, timeout=timeout + 600)
    if not p["rows"].is_file():
        exclusive_create_json(p["interrupted"], {"root_id": frame_root["root_id"],
                                                 "reason": "worker_wrote_no_row",
                                                 "stderr_tail": proc.stderr[-4000:]})
        return "no_row"
    row = read_json(p["rows"])
    return "worker_ok" if row.get("worker_ok") else "lenient_unevaluable"


def progress(root: Path, roots: list[dict[str, Any]], started: float) -> dict[str, Any]:
    states = {"rows": 0, "interrupted": 0, "claimed_without_row": 0}
    for frame_root in roots:
        p = paths(root, frame_root)
        if p["rows"].is_file():
            states["rows"] += 1
        elif p["interrupted"].is_file():
            states["interrupted"] += 1
        elif p["claims"].is_file():
            states["claimed_without_row"] += 1
    value = {"frozen_roots": len(roots), **states,
             "remaining": len(roots) - states["rows"] - states["interrupted"],
             "elapsed_seconds": round(time.monotonic() - started, 1),
             "disk_free_bytes": shutil.disk_usage(str(root)).free,
             "updated": time.strftime("%Y-%m-%dT%H:%M:%S")}
    atomic_json_dump(value, root / "execution/progress.json")
    return value


def run(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    protocol = load_protocol(root)
    protocol_sha = file_sha256(root / "frozen/protocol.json")
    roots = read_json(root / "frame/roots.json")
    mapping = read_json(root / "environment/checkout_map.json")["repositories"]
    jobs = int(protocol["resources"]["parallel_roots"])
    timeout = int(protocol["resources"]["lean_process_timeout_seconds"])
    started = time.monotonic()
    todo = []
    for frame_root in roots:
        p = paths(root, frame_root)
        if p["rows"].is_file() or p["interrupted"].is_file():
            continue
        if p["claims"].is_file():
            exclusive_create_json(p["interrupted"], {"root_id": frame_root["root_id"],
                                                     "reason": "claim_without_row_at_resume"})
            log(root, f"EXP65 INTERRUPTED {frame_root['root_id']} (claim without row)")
            continue
        todo.append(frame_root)
    log(root, f"EXP65 START protocol={protocol_sha[:12]} roots={len(roots)} todo={len(todo)} jobs={jobs}")
    done = 0
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = {pool.submit(execute, root, protocol_sha, r, mapping.get(r["slug"]), timeout): r
                   for r in todo}
        for future in as_completed(futures):
            frame_root = futures[future]
            try:
                status = future.result()
            except Exception as exc:
                status = f"runner_exception:{exc!r}"
                p = paths(root, frame_root)
                if not p["rows"].is_file() and not p["interrupted"].is_file():
                    exclusive_create_json(p["interrupted"], {"root_id": frame_root["root_id"],
                                                             "reason": status[:2000]})
            done += 1
            log(root, f"EXP65 {done}/{len(todo)} {frame_root['root_id']} {frame_root['slug']} {status}")
            if done % 8 == 0:
                progress(root, roots, started)
    killed = []
    for frame_root in roots:
        p = paths(root, frame_root)
        if p["rows"].is_file() and not p["retry_claims"].is_file() and killed_by_signal(read_json(p["rows"])):
            killed.append(frame_root)
    for index, frame_root in enumerate(killed, start=1):
        status = retry_killed(root, protocol_sha, frame_root, mapping[frame_root["slug"]], timeout)
        log(root, f"EXP65 RETRY {index}/{len(killed)} {frame_root['root_id']} {status}")
    value = progress(root, roots, started)
    summary = seal({"version": 1, "protocol_version": PROTOCOL_VERSION,
                    "protocol_sha256": protocol_sha, **value,
                    "operational_retries": len(killed),
                    "retries_still_killed": sum(
                        killed_by_signal(read_json(paths(root, r)["rows"])) for r in killed
                        if paths(root, r)["rows"].is_file()),
                    "execution_complete": value["remaining"] == 0})
    atomic_json_dump(summary, root / "execution/summary.json")
    log(root, f"EXP65 END rows={value['rows']} interrupted={value['interrupted']} remaining={value['remaining']}")
    return summary


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    return parser.parse_args()


if __name__ == "__main__":
    result = run(parse_args())
    raise SystemExit(0 if result["execution_complete"] else 2)
