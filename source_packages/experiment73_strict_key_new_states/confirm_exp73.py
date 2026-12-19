"""Execute a frozen-rule sample of the Exp73 failures again, each in isolation.

After the formal run is complete, the failures that are not idle steps are listed and, by the
rule frozen in the design, up to 40 per comparison, class and group (smallest SHA-256 of the
seed, the pair, the comparison and the tactic) and the shortest of every comparison, kind and
group are selected. For each, its two members are executed again with that tactic alone, in a
fresh state (one branch per member and tactic, up to 32 per Lean process). The analysis counts
a failure as confirmed when both isolated outcomes repeat. The decision uses the observed
failures; the confirmation is reported with it.
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from analyze_exp73 import evaluate_pair, failure_instances, load_stage, select_for_confirmation
from experiment73_protocol import (
    ARTIFACT_ROOT, CONFIRM_TIMEOUT, DEFAULT_JOBS, MEASURE_CHUNK, PROTOCOL_VERSION, ROOT_FIELDS, STAGES, VERSION,
    atomic_json_dump, file_sha256, json_sha256, read_jsonl, sealed_receipt, seal, write_once_jsonl,
)
from experiment73_runner import run_jobs


def confirm(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    stage = args.stage
    run = sealed_receipt(root / "execution" / stage / "summary.json", f"Exp73 {stage} run summary")
    if run.get("execution_complete") is not True:
        raise ValueError(f"the Exp73 {stage} run is not complete")
    data = load_stage(root, stage)
    base = root / "confirm" / stage
    instances = failure_instances([evaluate_pair(data, p) for p in data["pairs"]])
    selection = select_for_confirmation(root, data, instances)
    requests: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for i in selection:
        for member in (i["a"], i["b"]):
            if (member, i["tactic"]) not in requests[i["root_id"]]:
                requests[i["root_id"]].append((member, i["tactic"]))
    jobs = []
    for root_id in sorted(requests):
        r = data["roots"][root_id]
        items = requests[root_id]
        for k in range(0, len(items), MEASURE_CHUNK):
            jobs.append({"job_id": json_sha256(["confirm", stage, root_id, k])[:24], "root_id": root_id,
                         "order": "isolated", "root": {f: r[f] for f in ROOT_FIELDS},
                         "branches": [{"member_id": m, "tactic": data["plans"][m]["tactic"], "continuations": [t]}
                                      for m, t in items[k:k + MEASURE_CHUNK]]})
    write_once_jsonl(selection, base / "selection.jsonl", f"Exp73 {stage} confirmation selection")
    write_once_jsonl(jobs, base / "jobs.jsonl", f"Exp73 {stage} confirmation jobs")
    config = json_sha256([data["design"]["record_sha256"], file_sha256(base / "selection.jsonl")])

    def make_input(job: dict[str, Any]) -> dict[str, Any]:
        return {"job_id": job["job_id"], "stage": stage, "kind": "confirm", "order": "isolated",
                "artifact_root": str(root), "root": job["root"], "branches": job["branches"], "config_sha256": config}

    value = run_jobs(base, jobs, make_input, args.jobs, args.timeout, root / "logs" / f"confirm_{stage}.log",
                     f"EXP73-CONFIRM-{stage.upper()}")
    summary = seal({"version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage,
                    "design_record_sha256": data["design"]["record_sha256"],
                    "selection_sha256": file_sha256(base / "selection.jsonl"),
                    "jobs_sha256": file_sha256(base / "jobs.jsonl"),
                    "selected": len(selection), **value, "complete": value["remaining"] == 0})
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
    result = confirm(parse_args())
    raise SystemExit(0 if result["complete"] else 2)
