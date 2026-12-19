"""Reproduction gate: the lenient path must reproduce every archived record.

For each root the comparison covers the target identity, the pre-state, the
original authored endpoint, the authored replay, and for every candidate the
status, the goal count and the hashes of the raw, textual and structural
states. Textual hashes are compared with the normalizer that the archive used
(the Exp49 normalizer for the case series, the over-escaped Exp51 normalizer
for the strict frame). Diagnostics and timings are not compared.

The gate reads only the lenient fields of the Exp65 rows.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from experiment65_protocol import (
    ARTIFACT_ROOT, PROTOCOL_VERSION, atomic_json_dump, read_json, read_jsonl, safe_slug, seal,
)


def endpoint_differences(label: str, ours: dict[str, Any] | None,
                         ref: dict[str, Any] | None) -> list[str]:
    if ours is None or ref is None:
        return [] if ours is None and ref is None else [f"{label}: presence"]
    out = []
    if ours["raw_state_sha256"] != ref["raw_state_sha256"]:
        out.append(f"{label}: raw state")
    if ours["struct_state_sha256"] != ref["struct_state_sha256"]:
        out.append(f"{label}: struct state")
    if ours["archived_text_state_sha256"] != ref["text48_state_sha256"]:
        out.append(f"{label}: text state")
    for kind in ("raw", "text48", "struct"):
        if ref.get(f"{kind}_goal_count") is not None and ref[f"{kind}_goal_count"] != ours["goal_count"]:
            out.append(f"{label}: goal count ({kind})")
    return out


def branch_differences(label: str, ours: dict[str, Any], ref: dict[str, Any]) -> list[str]:
    lenient = ours["lenient"]
    out = []
    if lenient["executable"] != ref["executable"]:
        return [f"{label}: status {ref['executable']}->{lenient['executable']}"]
    if lenient["executable"]:
        if lenient["goal_count"] != ref["goal_count"]:
            out.append(f"{label}: goal count")
        out.extend(endpoint_differences(label, lenient["endpoint"], ref["states"]))
    elif lenient.get("failure_category") != ref.get("failure_category"):
        out.append(f"{label}: failure category")
    return out


def compare_root(row: dict[str, Any], ref: dict[str, Any]) -> list[str]:
    if row.get("theorem_id") != ref["theorem_id"]:
        return ["identity"]
    if row.get("target_found") is not True:
        return ["target not found"]
    out = []
    if row.get("pre_goal_count") != ref.get("pre_goal_count"):
        out.append("pre goal count")
    if row.get("candidate_order") != ref.get("candidate_order"):
        out.append("candidate order")
    out.extend(endpoint_differences("initial", row["initial_endpoint"], ref["initial"]))
    out.extend(endpoint_differences("original", row["original_authored_endpoint"], ref["original_authored"]))
    out.extend(branch_differences("authored", row["authored"], ref["authored"]))
    if len(row["branches"]) != len(ref["candidates"]):
        out.append("candidate count")
    for ours, theirs in zip(row["branches"], ref["candidates"]):
        if ours["tactic"] != theirs["tactic"]:
            out.append(f"{theirs['tactic']}: order")
            continue
        out.extend(branch_differences(theirs["tactic"], ours, theirs))
    if (row.get("worker_ok") is True) != (ref.get("worker_ok") is True):
        out.append(f"worker gate {ref.get('worker_ok')}->{row.get('worker_ok')}")
    return out


def row_path(root: Path, frame_root: dict[str, Any]) -> Path:
    return root / "execution/rows" / frame_root["frame"] / safe_slug(frame_root["slug"]) / f"{frame_root['rid']}.json"


def compare(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    roots = read_json(root / "frame/roots.json")
    refs = {r["frame_index"]: r for r in read_jsonl(root / "frame/reference.jsonl")}
    details = []
    counts: Counter[str] = Counter()
    for frame_root in roots:
        path = row_path(root, frame_root)
        ref = refs[frame_root["frame_index"]]
        if not path.is_file():
            counts["row_absent"] += 1
            details.append({"root_id": frame_root["root_id"], "differences": ["row absent"]})
            continue
        diffs = compare_root(read_json(path), ref)
        counts["exact" if not diffs else "different"] += 1
        if diffs:
            details.append({"root_id": frame_root["root_id"], "slug": frame_root["slug"],
                            "differences": diffs})
    by_kind = Counter(d.split(":")[-1].strip() for item in details for d in item["differences"])
    value = seal({
        "version": 1, "protocol_version": PROTOCOL_VERSION,
        "roots": len(roots), "counts": dict(counts),
        "difference_kinds": dict(by_kind),
        "reproduction_gate": counts.get("exact", 0) == len(roots),
        "differences": details,
        "scope": "lenient fields only; strict and audit fields are not read",
    })
    atomic_json_dump(value, root / "comparison/reference_comparison.json")
    print(json.dumps({k: value[k] for k in ("roots", "counts", "difference_kinds",
                                            "reproduction_gate")}, ensure_ascii=False, indent=2))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    return parser.parse_args()


if __name__ == "__main__":
    result = compare(parse_args())
    raise SystemExit(0 if result["reproduction_gate"] else 2)
