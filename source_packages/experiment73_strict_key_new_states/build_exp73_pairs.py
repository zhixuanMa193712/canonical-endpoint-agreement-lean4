"""Build the Exp73 pairs of a stage from the measurement rows. Seconds; nothing runs.

A root is evaluable when every one of its measurement processes completed, found the target,
saw the qualified initial state, and replayed the authored step to the original state.
Members: candidates that succeed under the strict rule, leave goals, and change the state under
the strict comparison. Two members form a pair of class
- strict, when their states agree in corrected text and in structure;
- text_only, when they agree in corrected text only;
- struct_only, when they agree in structure only.
At every root the pairs of each class are ordered by the SHA-256 of the seed, the root, the
class and the two members, and the first 8 strict, 4 text_only and 4 struct_only are kept.
Every pair belongs to the group of members of its class that share its state; the anchor of a
group is its member with the smallest candidate index among all members of the root. The anchors
are the states at which BFS-Prover-V2 samples the model continuations. Written once.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path
from typing import Any

from experiment73_protocol import (
    ARTIFACT_ROOT, CLASS_KEY, CLASSES, PAIR_SEED, PAIRS_PER_ROOT, PROTOCOL_VERSION, STAGES, VERSION, assert_sealed,
    atomic_json_dump, file_sha256, json_sha256, load_text, read_json, read_jsonl, sealed_receipt, seal,
    write_once_jsonl, pair_class,
)
from experiment73_runner import job_paths

KEYS = ("key_text", "key_text69", "key_struct", "key_strict", "key_named")


def root_rows(root: Path, stage: str) -> tuple[dict[str, Any], dict[str, list[tuple[dict, dict | None]]]]:
    summary = sealed_receipt(root / "measure" / stage / "summary.json", f"Exp73 {stage} measurement")
    if summary.get("execution_complete") is not True:
        raise ValueError(f"the Exp73 {stage} measurement is not complete")
    rows: dict[str, list[tuple[dict, dict | None]]] = defaultdict(list)
    for job in read_jsonl(root / "measure" / stage / "jobs.jsonl"):
        p = job_paths(root / "measure" / stage, job["job_id"])
        row = None
        if p["rows"].is_file():
            row = read_json(p["rows"])
            assert_sealed(row, f"Exp73 measurement row {job['job_id']}")
            if row.get("config_sha256") != summary["config_sha256"] or row["job_id"] != job["job_id"]:
                raise ValueError(f"an Exp73 measurement row does not belong to its job: {job['job_id']}")
        rows[job["root_id"]].append((job, row))
    return summary, rows


def root_evaluable(frame_root: dict[str, Any], rows: list[tuple[dict, dict | None]]) -> tuple[bool, str | None]:
    for job, row in rows:
        if row is None:
            return False, "no_row"
        if row.get("worker_ok") is not True:
            return False, row.get("error_type") or "worker_failed"
        r = row.get("root") or {}
        if (r.get("initial") or {}).get("key_strict") != frame_root["initial"]["key_strict"]:
            return False, "initial_state_differs"
        authored = r.get("authored") or {}
        if not authored.get("ok") or (authored.get("endpoint") or {}).get("key_strict") != \
                (r.get("original") or {}).get("key_strict"):
            return False, "authored_step_differs"
    return True, None


def members_of(frame_root: dict[str, Any], cands: list[dict[str, Any]],
               rows: list[tuple[dict, dict | None]]) -> list[dict[str, Any]]:
    by_id = {c["member_id"]: c for c in cands}
    out = []
    for job, row in rows:
        got = {b["member_id"]: b for b in row.get("branches") or []}
        for req in job["branches"]:
            rec = got[req["member_id"]]["branch"]
            end = rec.get("endpoint") or {}
            if not rec["ok"] or not end or end["goal_count"] == 0:
                continue
            if end["key_strict"] == frame_root["initial"]["key_strict"]:
                continue
            c = by_id[req["member_id"]]
            out.append({"member_id": c["member_id"], "root_id": frame_root["root_id"], "index": c["index"],
                        "tactic": c["tactic"], "sources": c["sources"], "goal_count": end["goal_count"],
                        **{k: end.get(k) for k in KEYS}, "raw_state_sha256": end["raw_state_sha256"],
                        "struct_state_sha256": end["struct_state_sha256"], "names": rec.get("names") or [],
                        "job_id": job["job_id"]})
    return sorted(out, key=lambda m: m["index"])


def source_label(member: dict[str, Any]) -> str:
    return "panel" if "panel" in member["sources"] else "bfs"


def build(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    stage = args.stage
    out = root / "frame" / stage
    target = out / "pairs_receipt.json"
    if target.exists():
        raise FileExistsError(f"the Exp73 {stage} pairs exist: {target}")
    sealed_receipt(out / "receipt.json", f"Exp73 {stage} roots")
    frame_roots = read_jsonl(out / "roots.jsonl")
    summary, rows = root_rows(root, stage)
    cands = {c["root_id"]: c["candidates"] for c in read_jsonl(root / "measure" / stage / "candidates.jsonl")}
    members, pairs, anchors, status = [], [], {}, []
    for r in frame_roots:
        ok, reason = root_evaluable(r, rows[r["root_id"]])
        entry: dict[str, Any] = {"root_id": r["root_id"], "slug": r["slug"], "arm": r["arm"], "evaluable": ok,
                                 "reason": reason}
        if not ok:
            status.append(entry)
            continue
        mine = members_of(r, cands[r["root_id"]], rows[r["root_id"]])
        by_class: dict[str, list[tuple[dict, dict]]] = defaultdict(list)
        for a, b in combinations(mine, 2):
            cls = pair_class(a, b)
            if cls is not None:
                by_class[cls].append((a, b))
        kept: list[dict[str, Any]] = []
        for cls in CLASSES:
            ordered = sorted(by_class[cls], key=lambda ab: json_sha256([PAIR_SEED, r["root_id"], cls,
                                                                        ab[0]["member_id"], ab[1]["member_id"]]))
            for a, b in ordered[:PAIRS_PER_ROOT[cls]]:
                group = a[CLASS_KEY[cls]]
                anchor = next(m for m in mine if m[CLASS_KEY[cls]] == group)
                kept.append({"pair_id": json_sha256([r["root_id"], a["member_id"], b["member_id"]])[:20],
                             "root_id": r["root_id"], "class": cls, "a": a["member_id"], "b": b["member_id"],
                             "sources": "+".join(sorted((source_label(a), source_label(b)))), "group": group,
                             "anchor_id": anchor["member_id"], "text69_equal": a["key_text69"] == b["key_text69"],
                             "named_equal": bool(a.get("key_named")) and a.get("key_named") == b.get("key_named"),
                             "slug": r["slug"], "arm": r["arm"]})
                anchors[anchor["member_id"]] = anchor
        in_pairs = {x for p in kept for x in (p["a"], p["b"])} | {p["anchor_id"] for p in kept}
        members += [m for m in mine if m["member_id"] in in_pairs]
        pairs += kept
        entry.update({"members": len(mine), "pairs_all": {c: len(by_class[c]) for c in CLASSES},
                      "pairs_kept": dict(Counter(p["class"] for p in kept))})
        status.append(entry)
    anchor_rows = []
    for mid, m in anchors.items():
        state = load_text(root, "state_raw", m["raw_state_sha256"])
        anchor_rows.append({"anchor_id": mid, "root_id": m["root_id"], "state": state,
                            "state_sha256": m["raw_state_sha256"]})
    anchor_rows.sort(key=lambda a: (a["root_id"], a["anchor_id"]))
    write_once_jsonl(members, out / "members.jsonl", f"Exp73 {stage} members")
    write_once_jsonl(pairs, out / "pairs.jsonl", f"Exp73 {stage} pairs")
    write_once_jsonl(anchor_rows, out / "anchors.jsonl", f"Exp73 {stage} anchors")
    write_once_jsonl(status, out / "root_status.jsonl", f"Exp73 {stage} root status")
    evaluable = [s for s in status if s["evaluable"]]
    with_strict = [s for s in evaluable if s["pairs_all"]["strict"] > 0]
    value = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage,
        "frame_receipt_sha256": file_sha256(out / "receipt.json"),
        "measure_summary_sha256": file_sha256(root / "measure" / stage / "summary.json"),
        "roots": len(frame_roots), "roots_evaluable": len(evaluable),
        "roots_not_evaluable": dict(Counter(s["reason"] for s in status if not s["evaluable"])),
        "roots_with_strict_pairs": len(with_strict),
        "roots_with_strict_pairs_by_arm": dict(Counter(s["arm"] for s in with_strict)),
        "pairs_all": {c: sum(s["pairs_all"][c] for s in evaluable) for c in CLASSES},
        "pairs_kept": dict(Counter(p["class"] for p in pairs)), "members": len(members), "anchors": len(anchor_rows),
        "files": {name: file_sha256(out / name) for name in ("members.jsonl", "pairs.jsonl", "anchors.jsonl",
                                                               "root_status.jsonl")},
    })
    atomic_json_dump(value, target)
    print(json.dumps({k: value[k] for k in ("stage", "roots", "roots_evaluable", "roots_not_evaluable",
                                            "roots_with_strict_pairs", "roots_with_strict_pairs_by_arm",
                                            "pairs_all", "pairs_kept", "members", "anchors")}, indent=2))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--stage", required=True, choices=STAGES)
    return parser.parse_args()


if __name__ == "__main__":
    build(parse_args())
