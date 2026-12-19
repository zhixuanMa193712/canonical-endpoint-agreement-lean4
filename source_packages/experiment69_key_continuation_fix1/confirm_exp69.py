"""Execute a frozen-rule sample of the Exp69 violations again, each in isolation.

After the run of a stage is complete, the violations are listed (analyze_exp69.py) and, by the
rule frozen in the design, up to 40 per key, class and group (smallest SHA-256 of the seed, the
pair, the key and the tactic) and the shortest of every key, kind and group are selected. For
every selected violation, each of its two members is executed again with that continuation
alone, in a fresh state (one branch request per member and continuation, up to 32 per Lean
process). The analysis counts a violation as confirmed when both isolated outcomes repeat.
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from experiment69_protocol import (
    ARTIFACT_ROOT, CONFIRM_TIMEOUT, DEFAULT_JOBS, PROTOCOL_VERSION, REPLAY_CHUNK, STAGES, VERSION, assert_sealed,
    atomic_json_dump, atomic_jsonl_dump, file_sha256, json_sha256, read_json, read_jsonl, seal,
)
from analyze_exp69 import evaluate_pair, load_stage, select_for_confirmation, violation_instances
from experiment69_runner import run_jobs


def confirm(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    stage = args.stage
    run = read_json(root / "execution" / stage / "summary.json")
    assert_sealed(run, f"Exp69 {stage} run summary")
    if run.get("execution_complete") is not True:
        raise ValueError(f"the Exp69 {stage} run is not complete")
    data = load_stage(root, stage)
    base = root / "confirm" / stage
    selection_path, jobs_path = base / "selection.jsonl", base / "jobs.jsonl"
    if not jobs_path.exists():
        instances = violation_instances([evaluate_pair(data, p) for p in data["pairs"]])
        selection = select_for_confirmation(root, data, instances)
        requests: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for i in selection:
            for member in (i["a"], i["b"]):
                if (member, i["tactic"]) not in requests[i["root_id"]]:
                    requests[i["root_id"]].append((member, i["tactic"]))
        jobs = []
        for root_id in sorted(requests):
            r = data["frame_roots"][root_id]
            items = requests[root_id]
            for k in range(0, len(items), REPLAY_CHUNK):
                jobs.append({"job_id": json_sha256(["confirm", stage, root_id, k])[:24], "root_id": root_id,
                             "order": "isolated",
                             "root": {key: r[key] for key in ("root_id", "slug", "commit", "file_path",
                                                              "source_file_sha256", "decl_name", "theorem_id",
                                                              "target_pos", "target_end_pos", "project")},
                             "branches": [{"member_id": m, "tactic": data["plans"][m]["tactic"], "continuations": [t]}
                                          for m, t in items[k:k + REPLAY_CHUNK]]})
        atomic_jsonl_dump(selection, selection_path)
        atomic_jsonl_dump(jobs, jobs_path)
    jobs = read_jsonl(jobs_path)
    config = json_sha256([data["design"]["record_sha256"], file_sha256(selection_path)])

    def make_input(job: dict[str, Any]) -> dict[str, Any]:
        return {"job_id": job["job_id"], "stage": stage, "kind": "confirm", "order": "isolated",
                "artifact_root": str(root), "root": job["root"], "branches": job["branches"], "config_sha256": config}

    value = run_jobs(base, jobs, make_input, args.jobs, args.timeout, root / "logs" / f"confirm_{stage}.log",
                     f"EXP69-CONFIRM-{stage.upper()}")
    summary = seal({"version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage,
                    "design_record_sha256": data["design"]["record_sha256"],
                    "selection_sha256": file_sha256(selection_path), "jobs_sha256": file_sha256(jobs_path),
                    "selected": len(read_jsonl(selection_path)), **value, "complete": value["remaining"] == 0})
    atomic_json_dump(summary, base / "summary.json")
    print(json.dumps(summary, indent=2))
    return summary


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--stage", default="formal", choices=STAGES)
    parser.add_argument("--jobs", type=int, default=DEFAULT_JOBS)
    parser.add_argument("--timeout", type=int, default=CONFIRM_TIMEOUT)
    return parser.parse_args()


if __name__ == "__main__":
    confirm(parse_args())
