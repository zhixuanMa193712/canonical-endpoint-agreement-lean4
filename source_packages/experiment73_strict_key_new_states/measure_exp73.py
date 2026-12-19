"""Execute the candidates of every Exp73 root of a stage, without continuations.

The candidates of a root are the 23 programs of Exp65 and then the distinct BFS-Prover-V2
samples that are not one of the programs (white space collapsed, empty and blocked texts
dropped). They are frozen in measure/<stage>/candidates.jsonl before Lean sees them. Each is
executed at its root with the Exp69 worker under the strict rule, up to 32 per fresh Lean
process; the row records the state each reaches, its keys and the names of its accessible
hypotheses. Rerunning resumes the remaining jobs.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from experiment73_protocol import (
    ARTIFACT_ROOT, DEFAULT_JOBS, MEASURE_CHUNK, MEASURE_TIMEOUT, PROTOCOL_VERSION, ROOT_FIELDS, STAGES, VERSION,
    atomic_json_dump, file_sha256, json_sha256, read_jsonl, root_candidates, sealed_receipt, seal,
    write_once_jsonl,
)
from experiment73_runner import run_jobs
from generate_exp73 import load_generation


def member_id(root_id: str, index: int) -> str:
    return json_sha256([root_id, index])[:16]


def build_jobs(root: Path, stage: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    sealed_receipt(root / "frame" / stage / "receipt.json", f"Exp73 {stage} roots")
    roots = read_jsonl(root / "frame" / stage / "roots.jsonl")
    generation = load_generation(root, stage, "roots")
    candidates, jobs = [], []
    for r in roots:
        record = generation[r["root_id"]]
        cands = root_candidates(record.get("samples") or [])
        for c in cands:
            c["member_id"] = member_id(r["root_id"], c["index"])
        candidates.append({"root_id": r["root_id"], "generation_status": record["status"],
                           "prompt_tokens": record.get("prompt_tokens"), "candidates": cands})
        for k in range(0, len(cands), MEASURE_CHUNK):
            chunk = cands[k:k + MEASURE_CHUNK]
            jobs.append({"job_id": json_sha256(["measure", stage, r["root_id"], k])[:24], "root_id": r["root_id"],
                         "order": "forward", "chunk": k // MEASURE_CHUNK, "root": {f: r[f] for f in ROOT_FIELDS},
                         "branches": [{"member_id": c["member_id"], "tactic": c["tactic"], "continuations": []}
                                      for c in chunk]})
    return candidates, jobs


def measure(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    stage = args.stage
    base = root / "measure" / stage
    candidates, jobs = build_jobs(root, stage)
    write_once_jsonl(candidates, base / "candidates.jsonl", f"Exp73 {stage} candidates")
    write_once_jsonl(jobs, base / "jobs.jsonl", f"Exp73 {stage} measurement jobs")
    config = json_sha256([file_sha256(root / "frame" / stage / "receipt.json"), file_sha256(base / "candidates.jsonl")])

    def make_input(job: dict[str, Any]) -> dict[str, Any]:
        return {"job_id": job["job_id"], "stage": stage, "kind": "measure", "order": "forward",
                "artifact_root": str(root), "root": job["root"], "branches": job["branches"], "config_sha256": config}

    value = run_jobs(base, jobs, make_input, args.jobs, args.timeout, root / "logs" / f"measure_{stage}.log",
                     f"EXP73-MEASURE-{stage.upper()}")
    summary = seal({"version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage, "config_sha256": config,
                    "roots": len(candidates), "candidates": sum(len(c["candidates"]) for c in candidates),
                    "files": {"candidates.jsonl": file_sha256(base / "candidates.jsonl"),
                              "jobs.jsonl": file_sha256(base / "jobs.jsonl")},
                    **value, "execution_complete": value["remaining"] == 0})
    atomic_json_dump(summary, base / "summary.json")
    print(json.dumps({k: summary[k] for k in ("stage", "roots", "candidates", "jobs", "rows", "complete_rows",
                                              "remaining", "execution_complete")}, indent=2))
    return summary


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--stage", required=True, choices=STAGES)
    parser.add_argument("--jobs", type=int, default=DEFAULT_JOBS)
    parser.add_argument("--timeout", type=int, default=MEASURE_TIMEOUT)
    return parser.parse_args()


if __name__ == "__main__":
    result = measure(parse_args())
    raise SystemExit(0 if result["execution_complete"] else 2)
