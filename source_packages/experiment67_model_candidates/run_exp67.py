"""Execute the frozen Exp67 candidates: one fresh Lean process per root, model and chunk.

A claim is written before a chunk starts. A chunk whose claim exists without a
row was interrupted; it is recorded as interrupted and is not retried under
the same protocol. Re-running this command resumes the remaining chunks.

Operational rule (frozen with the protocol): a Lean process killed by a signal
(for example by the out-of-memory killer) produced no outcome. Such a chunk is
executed once more, after the parallel pass, with no other chunk running. The
first row is kept under execution/attempt1. Timeouts and every other outcome
are final.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from experiment67_protocol import (
    ARTIFACT_ROOT, MODEL_ORDER, PACKAGE_ROOT, PROTOCOL_VERSION, assert_sealed, atomic_json_dump, chunks,
    exclusive_create_json, file_sha256, json_sha256, read_json, read_jsonl, seal, validate_locks,
)

LOCK = threading.Lock()
KILLED_RETURN_CODES = {137, 139, 134}
ROOT_FIELDS = ("root_id", "source", "arm", "frame", "slug", "commit", "file_path", "source_file_sha256",
               "decl_name", "theorem_id", "rid", "target_pos", "target_end_pos", "authored_tactic", "state")


def work_items(entries: list[dict[str, Any]], candidate_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One item per root, model and chunk, ordered chunk index first so heavy roots spread out."""
    by_root = {e["root_id"]: e for e in entries}
    items = []
    for row in candidate_rows:
        entry = by_root[row["root_id"]]
        texts = [c["text"] for c in row["candidates"]]
        for index, texts_chunk in enumerate(chunks(texts)):
            items.append({"entry": entry, "model": row["model"], "chunk_index": index, "candidates": texts_chunk,
                          "item_id": f"{row['root_id']}|{row['model']}|{index}"})
    order = {e["root_id"]: i for i, e in enumerate(entries)}
    items.sort(key=lambda it: (it["chunk_index"], order[it["entry"]["root_id"]], MODEL_ORDER.index(it["model"])))
    return items


def paths(base: Path, item: dict[str, Any]) -> dict[str, Path]:
    tail = Path(item["model"]) / f"{item['entry']['file']}.c{item['chunk_index']}.json"
    return {name: base / name / tail
            for name in ("inputs", "claims", "rows", "interrupted", "attempt1", "retry_claims")}


def worker_input(root: Path, item: dict[str, Any], project: str, config: str) -> dict[str, Any]:
    entry = item["entry"]
    return {**{k: entry[k] for k in ROOT_FIELDS}, "model": item["model"], "chunk_index": item["chunk_index"],
            "candidates": item["candidates"], "artifact_root": str(root), "project": project,
            "config_sha256": config}


def invoke(p: dict[str, Path], root: Path, timeout: int) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(PACKAGE_ROOT / "experiment67_worker.py"),
                           "--input", str(p["inputs"]), "--output", str(p["rows"]),
                           "--generated-dir", str(root / "generated"), "--timeout", str(timeout)],
                          cwd=PACKAGE_ROOT, text=True, capture_output=True, timeout=timeout + 600)


def killed_by_signal(row: dict[str, Any]) -> bool:
    process = row.get("process") or {}
    code = process.get("returncode")
    return (row.get("error_type") == "lean_process_failure" and process.get("timeout") is not True
            and code is not None and (code < 0 or code in KILLED_RETURN_CODES))


def execute(root: Path, base: Path, config: str, item: dict[str, Any], project: str | None,
            timeout: int) -> str:
    p = paths(base, item)
    if project is None:
        exclusive_create_json(p["interrupted"], {"item_id": item["item_id"], "reason": "repository_not_verified"})
        return "not_verified"
    inp = worker_input(root, item, project, config)
    atomic_json_dump(inp, p["inputs"])
    exclusive_create_json(p["claims"], {"item_id": item["item_id"], "protocol_sha256": config,
                                        "input_sha256": json_sha256(inp), "attempts_permitted": 1,
                                        "claimed_at": time.strftime("%Y-%m-%dT%H:%M:%S")})
    proc = invoke(p, root, timeout)
    if not p["rows"].is_file():
        exclusive_create_json(p["interrupted"], {"item_id": item["item_id"], "reason": "worker_wrote_no_row",
                                                 "stderr_tail": proc.stderr[-4000:]})
        return "no_row"
    return "worker_ok" if read_json(p["rows"]).get("worker_ok") else "not_evaluable"


def retry_killed(root: Path, base: Path, item: dict[str, Any], timeout: int) -> str:
    p = paths(base, item)
    first = read_json(p["rows"])
    exclusive_create_json(p["retry_claims"], {"item_id": item["item_id"], "reason": "lean process killed by a signal",
                                              "first_returncode": (first.get("process") or {}).get("returncode"),
                                              "first_row_sha256": first.get("record_sha256"), "attempt": 2})
    p["attempt1"].parent.mkdir(parents=True, exist_ok=True)
    p["rows"].replace(p["attempt1"])
    proc = invoke(p, root, timeout)
    if not p["rows"].is_file():
        exclusive_create_json(p["interrupted"], {"item_id": item["item_id"], "reason": "retry_wrote_no_row",
                                                 "stderr_tail": proc.stderr[-4000:]})
        return "retry_no_row"
    return "retry_worker_ok" if read_json(p["rows"]).get("worker_ok") else "retry_not_evaluable"


def execute_all(root: Path, base: Path, config: str, items: list[dict[str, Any]], mapping: dict[str, str],
                jobs: int, timeout: int, log_name: str) -> dict[str, Any]:
    started = time.monotonic()

    def log(line: str) -> None:
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with LOCK:
            (root / "logs").mkdir(parents=True, exist_ok=True)
            with (root / "logs" / log_name).open("a", encoding="utf-8") as handle:
                handle.write(f"{stamp} {line}\n")
        print(f"{stamp} {line}", flush=True)

    todo = []
    for item in items:
        p = paths(base, item)
        if p["rows"].is_file() or p["interrupted"].is_file():
            continue
        if p["claims"].is_file():
            exclusive_create_json(p["interrupted"], {"item_id": item["item_id"], "reason": "claim_without_row_at_resume"})
            log(f"EXP67 INTERRUPTED {item['item_id']} (claim without row)")
            continue
        todo.append(item)
    log(f"EXP67 START items={len(items)} todo={len(todo)} jobs={jobs}")
    done = 0
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = {pool.submit(execute, root, base, config, it, mapping.get(it["entry"]["slug"]), timeout): it
                   for it in todo}
        for future in as_completed(futures):
            item = futures[future]
            try:
                status = future.result()
            except Exception as exc:
                status = f"runner_exception:{exc!r}"
                p = paths(base, item)
                if not p["rows"].is_file() and not p["interrupted"].is_file():
                    exclusive_create_json(p["interrupted"], {"item_id": item["item_id"], "reason": status[:2000]})
            done += 1
            if status != "worker_ok" or done % 25 == 0:
                log(f"EXP67 {done}/{len(todo)} {item['item_id']} {status}")
    killed = [it for it in items if paths(base, it)["rows"].is_file()
              and not paths(base, it)["retry_claims"].is_file() and killed_by_signal(read_json(paths(base, it)["rows"]))]
    for index, item in enumerate(killed, start=1):
        log(f"EXP67 RETRY {index}/{len(killed)} {item['item_id']} {retry_killed(root, base, item, timeout)}")
    rows = sum(paths(base, it)["rows"].is_file() for it in items)
    interrupted = sum(paths(base, it)["interrupted"].is_file() and not paths(base, it)["rows"].is_file() for it in items)
    value = {"items": len(items), "rows": rows, "interrupted": interrupted,
             "remaining": len(items) - rows - interrupted, "operational_retries": len(killed),
             "elapsed_seconds": round(time.monotonic() - started, 1),
             "disk_free_bytes": shutil.disk_usage(str(root)).free}
    log(f"EXP67 END rows={rows} interrupted={interrupted} remaining={value['remaining']}")
    return value


def load_protocol(root: Path) -> dict[str, Any]:
    protocol = read_json(root / "frozen/protocol.json")
    assert_sealed(protocol, "Exp67 protocol")
    validate_locks(protocol)
    for relative, sha in protocol["frozen_files"].items():
        if file_sha256(root / relative) != sha:
            raise ValueError(f"file changed after freeze: {relative}")
    return protocol


def run(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    protocol = load_protocol(root)
    config = file_sha256(root / "frozen/protocol.json")
    entries = read_jsonl(root / "inputs/formal.jsonl")
    items = work_items(entries, read_jsonl(root / "candidates/formal.jsonl"))
    mapping = read_json(root / "environment/checkout_map.json")["repositories"]
    value = execute_all(root, root / "execution", config, items, mapping,
                        int(protocol["resources"]["parallel_processes"]),
                        int(protocol["resources"]["lean_process_timeout_seconds"]), "run.log")
    summary = seal({"version": 1, "protocol_version": PROTOCOL_VERSION, "protocol_sha256": config, **value,
                    "execution_complete": value["remaining"] == 0})
    atomic_json_dump(summary, root / "execution/summary.json")
    return summary


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    return parser.parse_args()


if __name__ == "__main__":
    result = run(parse_args())
    raise SystemExit(0 if result["execution_complete"] else 2)
