"""Freeze the Exp69 pilot or formal stage before any continuation runs.

The freeze refuses unless the frame, the replay and the generation of the stage are complete
and unchanged, and, for the formal stage, the pilot passed its gate. For the pilot it also runs
the Lean test cases of the continuation mode (tests/ContinuationCases.lean) and requires the
recorded outcomes. It then fixes, for every qualified member of a pair whose two members both
qualified, the list of continuations:

1. the 23 programs, in their Exp65 order;
2. the model continuations of the anchor of the member's structural group and of its textual
   group (the distinct samples of BFS-Prover-V2 at the anchor state);
3. `exact n`, `clear n` and `revert n` for every accessible hypothesis name n of the qualified
   members of those two groups.

A tactic that falls in several groups is executed once and counted in each. The jobs execute up
to 8 members of a root per Lean process; the pilot runs every job a second time with the members
and the continuations in reverse order. An existing freeze is never overwritten.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from experiment69_protocol import (
    ARTIFACT_ROOT, BOTH_SAMPLE_MAX, CLASS_KEYS, CLASSES, CONFIRM_PER_CELL, CONFIRM_SEED, CONTINUATION_CHUNK,
    CONTINUATION_TIMEOUT, DEFAULT_JOBS, GENERATION_MODEL, GROUPS, LEAN_FILE_NAME, PACKAGE_ROOT, PREDECESSOR, PROBES,
    PROGRAMS,
    PROTOCOL_VERSION, SAMPLE_SEED, SAMPLES_PER_ANCHOR, SAMPLING, STAGES, TARGET_TOOLCHAIN, VERSION, assert_sealed,
    atomic_json_dump, atomic_jsonl_dump, file_sha256, implementation_locks, json_sha256, probe_tactics, read_json,
    read_jsonl, seal,
)

ANALYSIS_PLAN = {
    "unit": "a pair of qualified members of one root whose endpoints agree under a key",
    "keys": {"text": "primary, the textual key of the manuscript", "struct": "primary, the structural key",
             "named": "prespecified secondary key: the structural record with the names of accessible "
                      "hypotheses and instance-implicit arguments of constants replaced by their class; "
                      "computed for the same states, analysed for the executed pairs it merges"},
    "classes": {"text_only": "agree under the textual key only (all kept)",
                "struct_only": "agree under the structural key only (all kept)",
                "both": f"agree under both (seeded sample of at most {BOTH_SAMPLE_MAX})"},
    "keys_by_class": {c: list(k) for c, k in CLASS_KEYS.items()},
    "continuation_groups": {"programs": "the 23 programs", "model": f"{SAMPLES_PER_ANCHOR} samples of "
                            f"{GENERATION_MODEL} at the anchor of the pair's group under the key",
                            "names": "exact n, clear n, revert n for the accessible names of the group",
                            "any": "the union"},
    "comparison": "a continuation is compared on the two members when both executed it; for the named key "
                  "the model group is the model continuations both executed",
    "success": "the strict rule of Exp65 applied to the root proof after the continuation; a continuation runs "
               "on all remaining goals, as the next tactic of a proof would",
    "violation": "a pair violates a key in a group when some continuation of the group succeeds on one member "
                 "only (success differs), or succeeds on both and the results differ under that key (result "
                 "differs)",
    "primary_measure": "for each key, class and group: violating pairs / compared pairs, with the 95% Wilson "
                       "interval; also the two kinds separately",
    "descriptive": ["roots with a violating pair", "pairs by the sources of their members", "arm (start, "
                    "middle, other)", "the continuation heads behind the violations",
                    "the shortest confirmed instance of every key, kind and group"],
    "incomplete": "a pair whose rows are incomplete is not compared and is listed",
    "confirmation": f"after the formal run, up to {CONFIRM_PER_CELL} violations per key, class and group "
                    f"(smallest SHA-256 with seed {CONFIRM_SEED}) and the shortest violation of every key, kind "
                    "and group are executed again in isolation (the branch, then that continuation alone, in a "
                    "fresh state); an instance is confirmed when both outcomes repeat",
    "pilot_gate": "pilot_go when every pilot job is complete, the forward and the reverse runs give the same "
                  "outcome for every member and continuation, and the Lean test cases matched",
}


def run_cases(out_dir: Path) -> dict[str, Any]:
    proc = subprocess.run([sys.executable, str(PACKAGE_ROOT / "tests/run_continuation_cases.py"),
                           str(PACKAGE_ROOT / LEAN_FILE_NAME), str(out_dir),
                           "--expected", str(PACKAGE_ROOT / "tests/continuation_cases_expected.json")],
                          cwd=PACKAGE_ROOT / "tests", capture_output=True, text=True, timeout=3600)
    return {"returncode": proc.returncode, "matched": proc.returncode == 0,
            "stdout_tail": proc.stdout[-2000:], "stderr_tail": proc.stderr[-2000:]}


def continuation_plan(r: dict[str, Any], pairs: list[dict[str, Any]], qualified: dict[str, dict[str, Any]],
                      generation: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """For every member of the eligible pairs of root r: its continuations and their groups."""
    members = {m["member_id"]: m for m in r["members"]}
    in_key = {key: {x for p in pairs if key in CLASS_KEYS[p["class"]] for x in (p["a"], p["b"])} for key in ("text", "struct")}
    group_members = {key: defaultdict(list) for key in in_key}
    for m in r["members"]:
        for key in in_key:
            if m["member_id"] in in_key[key]:
                group_members[key][m[f"key_{key}"]].append(m["member_id"])
    plan = {}
    for m in r["members"]:
        mid = m["member_id"]
        if not any(mid in in_key[k] for k in in_key):
            continue
        labels: dict[str, list[str]] = {}

        def add(text: str, label: str) -> None:
            labels.setdefault(text, [])
            if label not in labels[text]:
                labels[text].append(label)

        for text in PROGRAMS:
            add(text, "programs")
        anchors, names = {}, set()
        for key in ("struct", "text"):
            if mid not in in_key[key]:
                continue
            value = m[f"key_{key}"]
            anchor = r["anchor_of"][key][value]
            record = generation.get(anchor) or {}
            anchors[key] = {"anchor_id": anchor, "status": record.get("status")}
            for text in record.get("continuations") or []:
                add(text, f"model:{key}")
            for other in group_members[key][value]:
                names.update(qualified[other].get("names") or [])
        for text in probe_tactics(names):
            add(text, "names")
        plan[mid] = {"member_id": mid, "root_id": r["root_id"], "tactic": members[mid]["tactic"],
                     "continuations": list(labels), "labels": labels, "anchors": anchors,
                     "names": sorted(names)}
    return plan


def freeze(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    stage = args.stage
    out = root / "frozen" / stage
    design_path = out / "design.json"
    if design_path.exists():
        raise FileExistsError(f"Exp69 {stage} already frozen: {design_path}")
    frame = read_json(root / "frame/receipt.json")
    assert_sealed(frame, "Exp69 frame receipt")
    for name, sha in frame["files"].items():
        if file_sha256(root / "frame" / name) != sha:
            raise ValueError(f"the Exp69 frame changed after it was built: {name}")
    replay = read_json(root / "replay" / stage / "summary.json")
    assert_sealed(replay, f"Exp69 {stage} replay summary")
    if replay.get("complete") is not True or replay["frame_receipt_sha256"] != file_sha256(root / "frame/receipt.json") \
            or replay["members_sha256"] != file_sha256(root / "replay" / stage / "members.jsonl"):
        raise ValueError(f"the Exp69 {stage} replay is incomplete or belongs to another frame")
    generation = read_json(root / "generation" / stage / "receipt.json")
    assert_sealed(generation, f"Exp69 {stage} generation receipt")
    if generation.get("complete") is not True or generation["frame_receipt_sha256"] != file_sha256(root / "frame/receipt.json"):
        raise ValueError(f"the Exp69 {stage} generation is incomplete or belongs to another frame")
    for lock in generation["generation_locks"]:
        if file_sha256(PACKAGE_ROOT / lock["path"]) != lock["sha256"]:
            raise ValueError(f"the generation code changed after the generation: {lock['path']}")
    cases = None
    pilot_sha = None
    if stage == "pilot":
        cases = run_cases(out / "continuation_cases")
        if not cases["matched"]:
            raise ValueError(f"the Lean test cases of the continuation mode did not match:\n{cases['stdout_tail']}"
                             f"\n{cases['stderr_tail']}")
    else:
        pilot = read_json(root / "analysis/pilot/summary.json")
        assert_sealed(pilot, "Exp69 pilot analysis")
        if pilot.get("pilot_go") is not True:
            raise ValueError("the Exp69 pilot did not pass its gate")
        pilot_sha = file_sha256(root / "analysis/pilot/summary.json")
    roots = read_jsonl(root / "frame" / f"roots_{stage}.jsonl")
    frame_pairs = read_jsonl(root / "frame" / f"pairs_{stage}.jsonl")
    replay_members = {m["member_id"]: m for m in read_jsonl(root / "replay" / stage / "members.jsonl")}
    qualified = {k: v for k, v in replay_members.items() if v["qualified"]}
    records = {}
    for a in read_jsonl(root / "frame" / f"anchors_{stage}.jsonl"):
        records[a["anchor_id"]] = read_json(root / "generation" / stage / f"{a['anchor_id']}.json")
    pairs_by_root = defaultdict(list)
    excluded = Counter()
    for p in frame_pairs:
        if p["a"] in qualified and p["b"] in qualified:
            na, nb = qualified[p["a"]].get("key_named"), qualified[p["b"]].get("key_named")
            pairs_by_root[p["root_id"]].append(dict(p, named_equal=bool(na and na == nb)))
        else:
            excluded[p["class"]] += 1
    plans, pairs, jobs = {}, [], []
    for r in roots:
        root_pairs = pairs_by_root.get(r["root_id"], [])
        if not root_pairs:
            continue
        plan = continuation_plan(r, root_pairs, qualified, records)
        plans.update(plan)
        pairs += root_pairs
        ordered = [m["member_id"] for m in r["members"] if m["member_id"] in plan]
        for order in (("forward", "reverse") if stage == "pilot" else ("forward",)):
            ids = ordered if order == "forward" else ordered[::-1]
            for k in range(0, len(ids), CONTINUATION_CHUNK):
                chunk = ids[k:k + CONTINUATION_CHUNK]
                branches = [{"member_id": mid, "tactic": plan[mid]["tactic"],
                             "continuations": plan[mid]["continuations"] if order == "forward"
                             else plan[mid]["continuations"][::-1]} for mid in chunk]
                jobs.append({"job_id": json_sha256(["continue", stage, r["root_id"], order, k])[:24],
                             "root_id": r["root_id"], "order": order,
                             "root": {key: r[key] for key in ("root_id", "slug", "commit", "file_path",
                                                              "source_file_sha256", "decl_name", "theorem_id",
                                                              "target_pos", "target_end_pos", "project")},
                             "branches": branches})
    if not pairs:
        raise ValueError(f"no Exp69 {stage} pair has two qualified members")
    atomic_jsonl_dump(list(plans.values()), out / "members.jsonl")
    atomic_jsonl_dump(pairs, out / "pairs.jsonl")
    atomic_jsonl_dump(jobs, out / "jobs.jsonl")
    label_counts = Counter(lab for p in plans.values() for labs in p["labels"].values() for lab in labs)
    value = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage,
        "frozen_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "toolchain": TARGET_TOOLCHAIN, "lean_worker_sha256": file_sha256(PACKAGE_ROOT / LEAN_FILE_NAME),
        "predecessor": PREDECESSOR,
        "frame_receipt_sha256": file_sha256(root / "frame/receipt.json"),
        "replay_summary_sha256": file_sha256(root / "replay" / stage / "summary.json"),
        "generation_receipt_sha256": file_sha256(root / "generation" / stage / "receipt.json"),
        "pilot_analysis_sha256": pilot_sha, "continuation_cases": cases,
        "pairs": len(pairs), "pairs_by_class": dict(Counter(p["class"] for p in pairs)),
        "pairs_named_equal": sum(p["named_equal"] for p in pairs),
        "pairs_excluded_by_replay": dict(excluded),
        "members": len(plans), "roots": len({p["root_id"] for p in pairs}),
        "continuations": sum(len(p["continuations"]) for p in plans.values()),
        "continuations_by_group": dict(label_counts), "jobs": len(jobs),
        "files": {name: file_sha256(out / name) for name in ("members.jsonl", "pairs.jsonl", "jobs.jsonl")},
        "programs": list(PROGRAMS), "probes": list(PROBES), "groups": list(GROUPS), "classes": list(CLASSES),
        "sampling": SAMPLING, "samples_per_anchor": SAMPLES_PER_ANCHOR,
        "seeds": {"both_sample": SAMPLE_SEED, "confirmation": CONFIRM_SEED},
        "resources": {"members_per_process": CONTINUATION_CHUNK, "default_parallel": DEFAULT_JOBS,
                      "process_timeout_seconds": CONTINUATION_TIMEOUT,
                      "heartbeats": "the root file's limit, for each branch and each continuation separately",
                      "attempts_per_job": 1, "operational_retry": "one sequential retry for a Lean process "
                      "killed by a signal; timeouts and every other outcome are final"},
        "analysis_plan": ANALYSIS_PLAN, "implementation_locks": implementation_locks(),
    })
    atomic_json_dump(value, design_path)
    print(json.dumps({k: value[k] for k in ("stage", "roots", "members", "pairs", "pairs_by_class", "pairs_named_equal",
                                            "pairs_excluded_by_replay", "continuations", "continuations_by_group",
                                            "jobs")} | {"design_sha256": file_sha256(design_path),
                                                        "continuation_cases_matched": (cases or {}).get("matched")},
                     indent=2))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--stage", required=True, choices=STAGES)
    return parser.parse_args()


if __name__ == "__main__":
    freeze(parse_args())
