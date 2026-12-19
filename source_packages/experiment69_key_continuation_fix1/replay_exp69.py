"""Replay the members of the Exp69 frame, without any continuation.

At every frame root, the member tactics are executed again with the Exp69 worker (strict path,
as in Exp65 to Exp67), up to 32 per Lean process. A root qualifies when its target is found, its
initial state has the archived textual and structural keys, and the authored step succeeds
strictly and reaches the archived endpoint. A member qualifies when its root qualifies and its
replay succeeds strictly with the archived goal count and the archived textual and structural
keys. The replay also records, for every member, the names of the accessible hypotheses of its
first goal and its key under the named record. Only qualified members enter the freeze. No
continuation is executed here.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from experiment69_protocol import (
    ARTIFACT_ROOT, DEFAULT_JOBS, PROTOCOL_VERSION, REPLAY_CHUNK, REPLAY_TIMEOUT, STAGES, VERSION, assert_sealed,
    atomic_json_dump, atomic_jsonl_dump, file_sha256, json_sha256, read_json, read_jsonl, seal,
)
from experiment69_runner import job_paths, run_jobs

ROOT_KEYS = ("root_id", "slug", "commit", "file_path", "source_file_sha256", "decl_name", "theorem_id",
             "target_pos", "target_end_pos", "project")


def replay_jobs(roots: list[dict[str, Any]], stage: str) -> list[dict[str, Any]]:
    jobs = []
    for r in roots:
        members = r["members"]
        for k in range(0, len(members), REPLAY_CHUNK):
            chunk = members[k:k + REPLAY_CHUNK]
            jobs.append({"job_id": json_sha256(["replay", stage, r["root_id"], k])[:24], "root_id": r["root_id"],
                         "root": {key: r[key] for key in ROOT_KEYS},
                         "branches": [{"member_id": m["member_id"], "tactic": m["tactic"], "continuations": []}
                                      for m in chunk]})
    return jobs


def root_ok(row: dict[str, Any], frame_root: dict[str, Any]) -> tuple[bool, str | None]:
    root = row.get("root") or {}
    if row.get("error_type") == "source_identity_mismatch":
        return False, "source_identity_mismatch"
    if root.get("targetFound") is not True:
        return False, "target_not_found"
    initial, original = root.get("initial") or {}, root.get("original") or {}
    if any(initial.get(k) != frame_root["initial"][k] for k in ("key_text", "key_struct")):
        return False, "initial_state_differs"
    authored = root.get("authored") or {}
    end = authored.get("endpoint") or {}
    if not authored.get("ok") or any(end.get(k) != frame_root["original"][k] for k in ("key_text", "key_struct")):
        return False, "authored_step_differs"
    if any(original.get(k) != frame_root["original"][k] for k in ("key_text", "key_struct")):
        return False, "authored_endpoint_differs"
    return True, None


def summarize(root: Path, stage: str, roots: list[dict[str, Any]], jobs: list[dict[str, Any]]) -> dict[str, Any]:
    base = root / "replay" / stage
    by_root = {r["root_id"]: r for r in roots}
    out, reasons, complete = [], Counter(), True
    for job in jobs:
        p = job_paths(base, job["job_id"])
        frame_root = by_root[job["root_id"]]
        members = {m["member_id"]: m for m in frame_root["members"]}
        if not p["rows"].is_file():
            complete = complete and p["interrupted"].is_file()
            for b in job["branches"]:
                out.append({"member_id": b["member_id"], "root_id": job["root_id"], "qualified": False,
                            "reason": "no_row"})
                reasons["no_row"] += 1
            continue
        row = read_json(p["rows"])
        assert_sealed(row, f"Exp69 replay row {job['job_id']}")
        ok, why = root_ok(row, frame_root)
        got = {b["member_id"]: b for b in row.get("branches") or []}
        for b in job["branches"]:
            m, rec = members[b["member_id"]], got.get(b["member_id"])
            reason = why
            if reason is None:
                if rec is None:
                    reason = "branch_missing"
                else:
                    end = rec["branch"].get("endpoint") or {}
                    if not rec["branch"]["ok"]:
                        reason = "branch_not_strict_success"
                    elif end.get("goal_count") != m["goal_count"]:
                        reason = "goal_count_differs"
                    elif end.get("key_text") != m["key_text"]:
                        reason = "text_key_differs"
                    elif end.get("key_struct") != m["key_struct"]:
                        reason = "struct_key_differs"
            reasons[reason or "qualified"] += 1
            value = {"member_id": b["member_id"], "root_id": job["root_id"], "qualified": reason is None,
                     "reason": reason, "job_id": job["job_id"]}
            if rec is not None:
                end = rec["branch"].get("endpoint") or {}
                value.update({"names": rec["branch"].get("names") or [], "key_named": end.get("key_named"),
                              "raw_state_sha256": end.get("raw_state_sha256")})
            out.append(value)
    atomic_jsonl_dump(out, base / "members.jsonl")
    summary = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage, "complete": complete,
        "frame_receipt_sha256": file_sha256(root / "frame/receipt.json"),
        "jobs": len(jobs), "jobs_sha256": file_sha256(base / "jobs.jsonl"),
        "members": len(out), "qualified": sum(m["qualified"] for m in out), "reasons": dict(reasons),
        "roots": len(roots), "roots_with_qualified_members": len({m["root_id"] for m in out if m["qualified"]}),
        "members_sha256": file_sha256(base / "members.jsonl"), "continuations_executed": 0,
    })
    atomic_json_dump(summary, base / "summary.json")
    return summary


def run(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    receipt = read_json(root / "frame/receipt.json")
    assert_sealed(receipt, "Exp69 frame receipt")
    roots_path = root / "frame" / f"roots_{args.stage}.jsonl"
    if file_sha256(roots_path) != receipt["files"][roots_path.name]:
        raise ValueError("the Exp69 frame changed after it was built")
    roots = read_jsonl(roots_path)
    missing = sorted({r["slug"] for r in roots if not r.get("project")})
    if missing:
        raise ValueError(f"no checkout for {missing}")
    jobs = replay_jobs(roots, args.stage)
    base = root / "replay" / args.stage
    jobs_path = base / "jobs.jsonl"
    if jobs_path.exists():
        if [j["job_id"] for j in read_jsonl(jobs_path)] != [j["job_id"] for j in jobs]:
            raise ValueError("the Exp69 replay jobs changed")
    else:
        atomic_jsonl_dump(jobs, jobs_path)
    config = file_sha256(root / "frame/receipt.json")

    def make_input(job: dict[str, Any]) -> dict[str, Any]:
        return {"job_id": job["job_id"], "stage": args.stage, "kind": "replay", "artifact_root": str(root),
                "root": job["root"], "branches": job["branches"], "config_sha256": config}

    run_jobs(base, jobs, make_input, args.jobs, args.timeout, root / "logs" / f"replay_{args.stage}.log",
             f"EXP69-REPLAY-{args.stage.upper()}")
    value = summarize(root, args.stage, roots, jobs)
    print(json.dumps({k: value[k] for k in ("stage", "complete", "jobs", "members", "qualified", "reasons",
                                            "roots", "roots_with_qualified_members")}, indent=2))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--stage", required=True, choices=STAGES)
    parser.add_argument("--jobs", type=int, default=DEFAULT_JOBS)
    parser.add_argument("--timeout", type=int, default=REPLAY_TIMEOUT)
    return parser.parse_args()


if __name__ == "__main__":
    run(parse_args())
