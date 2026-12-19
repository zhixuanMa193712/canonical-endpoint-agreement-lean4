"""Turn the samples into candidates and freeze them before Lean sees them.

For each root and model, samples whose text agrees after collapsing white
space are one candidate; the candidate is executed with the text of its first
sample, stripped. Empty samples and samples containing a blocked substring
(tactics that would run arbitrary programs) are counted and dropped. The
candidates keep the order of their first sample, carry their sample count and
the flag of the sixteen most frequent (ties broken by first sample), and are
cut into chunks of 32 for execution. The formal candidate set is written once.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from experiment67_protocol import (
    ARTIFACT_ROOT, BLOCKED_SUBSTRINGS, CHUNK_SIZE, MODEL_ORDER, PROTOCOL_VERSION, TOP_SENSITIVITY,
    assert_sealed, atomic_json_dump, atomic_jsonl_dump, build_candidates, chunks, file_sha256, read_json,
    read_jsonl, seal,
)
from generate_exp67 import output_path

CANDIDATE_RULES = __doc__


def build(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    target = root / "candidates" / f"{args.set}_receipt.json"
    if target.exists() and (args.set == "formal" or not args.force):
        raise FileExistsError(f"candidates already built: {target}")
    generation = read_json(root / "generation" / args.set / "receipt.json")
    assert_sealed(generation, "generation receipt")
    if generation.get("generation_complete") is not True:
        raise ValueError("generation is not complete; rerun generate_exp67.py first")
    if args.set == "formal":
        frozen = root / "frozen/generation_protocol.json"
        if generation["generation_protocol_sha256"] != file_sha256(frozen):
            raise ValueError("the formal generation did not run under the frozen generation protocol")
    entries = read_jsonl(root / "inputs" / f"{args.set}.jsonl")
    rows = []
    totals = {m: {"roots": 0, "samples": 0, "candidates": 0, "chunks": 0, "excluded": {}, "statuses": {}}
              for m in MODEL_ORDER}
    for entry in entries:
        for model in MODEL_ORDER:
            record = read_json(output_path(root, args.set, model, entry["file"]))
            if record.get("root_id") != entry["root_id"] or record.get("state_sha256") not in (None, entry["state_sha256"]):
                raise ValueError(f"generation output does not match its root: {entry['root_id']}")
            t = totals[model]
            t["roots"] += 1
            t["statuses"][record["status"]] = t["statuses"].get(record["status"], 0) + 1
            candidates, excluded = build_candidates(record.get("samples", []))
            for k, v in excluded.items():
                t["excluded"][k] = t["excluded"].get(k, 0) + v
            texts = [c["text"] for c in candidates]
            t["samples"] += len(record.get("samples", []))
            t["candidates"] += len(candidates)
            t["chunks"] += len(chunks(texts))
            rows.append({"root_id": entry["root_id"], "file": entry["file"], "model": model,
                         "generation_status": record["status"], "samples": len(record.get("samples", [])),
                         "excluded": excluded, "candidates": candidates, "chunks": len(chunks(texts)),
                         "generation_output_sha256": file_sha256(output_path(root, args.set, model, entry["file"]))})
    atomic_jsonl_dump(rows, root / "candidates" / f"{args.set}.jsonl")
    value = seal({
        "version": 1, "protocol_version": PROTOCOL_VERSION, "set": args.set, "rules": CANDIDATE_RULES,
        "chunk_size": CHUNK_SIZE, "top_sensitivity": TOP_SENSITIVITY,
        "blocked_substrings": list(BLOCKED_SUBSTRINGS),
        "generation_receipt_sha256": file_sha256(root / "generation" / args.set / "receipt.json"),
        "candidates_sha256": file_sha256(root / "candidates" / f"{args.set}.jsonl"),
        "totals": totals, "scientific_candidate_tactics_executed": 0,
    })
    atomic_json_dump(value, target)
    print(json.dumps({"set": args.set, "totals": totals}, indent=2))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--set", choices=("pilot", "formal"), required=True)
    parser.add_argument("--force", action="store_true", help="rebuild the pilot candidates")
    return parser.parse_args()


if __name__ == "__main__":
    build(parse_args())
