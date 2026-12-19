"""Execute the frozen Exp73 continuation jobs of one stage.

Every job is one fresh Lean process at one root: it executes up to 8 members and, from the state
each reaches, its frozen next tactics (see experiment73_runner.py for claims, interruptions and
the one operational retry). Rerunning resumes the remaining jobs.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from experiment73_protocol import (
    ARTIFACT_ROOT, CONTINUATION_TIMEOUT, DEFAULT_JOBS, PROTOCOL_VERSION, STAGES, VERSION, assert_sealed,
    atomic_json_dump, file_sha256, read_json, read_jsonl, seal, validate_locks,
)
from experiment73_runner import run_jobs


def load_design(root: Path, stage: str, check_locks: bool = True) -> dict[str, Any]:
    design = read_json(root / "frozen" / stage / "design.json")
    assert_sealed(design, f"Exp73 {stage} design")
    for name, sha in design["files"].items():
        if file_sha256(root / "frozen" / stage / name) != sha:
            raise ValueError(f"Exp73 {stage} frozen file changed: {name}")
    if check_locks:
        validate_locks(design["implementation_locks"])
    return design


def run(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    design = load_design(root, args.stage)
    jobs = read_jsonl(root / "frozen" / args.stage / "jobs.jsonl")
    base = root / "execution" / args.stage

    def make_input(job: dict[str, Any]) -> dict[str, Any]:
        return {"job_id": job["job_id"], "stage": args.stage, "kind": "continue", "order": job["order"],
                "artifact_root": str(root), "root": job["root"], "branches": job["branches"],
                "config_sha256": design["record_sha256"]}

    value = run_jobs(base, jobs, make_input, args.jobs, args.timeout, root / "logs" / f"run_{args.stage}.log",
                     f"EXP73-RUN-{args.stage.upper()}")
    summary = seal({"version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": args.stage,
                    "design_record_sha256": design["record_sha256"], **value,
                    "execution_complete": value["remaining"] == 0})
    atomic_json_dump(summary, base / "summary.json")
    print(json.dumps(summary, indent=2))
    return summary


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--stage", required=True, choices=STAGES)
    parser.add_argument("--jobs", type=int, default=DEFAULT_JOBS)
    parser.add_argument("--timeout", type=int, default=CONTINUATION_TIMEOUT)
    return parser.parse_args()


if __name__ == "__main__":
    result = run(parse_args())
    raise SystemExit(0 if result["execution_complete"] else 2)
