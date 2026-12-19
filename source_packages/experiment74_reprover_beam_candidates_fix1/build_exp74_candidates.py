"""Turn the six beam searches of every root into one frozen candidate list before Lean sees it.

For each root, the outputs of the six widths are read from the widest down,
each in beam order; outputs whose text agrees after collapsing white space are
one candidate, executed with the text of its first occurrence, stripped. Every
candidate records the rank of its first occurrence in each width whose output
holds it, so the candidate set of any width can be recovered. Empty outputs
and outputs containing a blocked substring are counted per width and dropped.
The list is cut into chunks of 32 for execution. The formal candidates are
written once.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from experiment74_protocol import (
    ARTIFACT_ROOT, BLOCKED_SUBSTRINGS, CHUNK_SIZE, PROTOCOL_VERSION, WIDTHS, assert_sealed, atomic_json_dump,
    atomic_jsonl_dump, build_beam_candidates, chunks, file_sha256, read_json, read_jsonl, seal, width_candidates,
)
from generate_exp74 import output_path

CANDIDATE_RULES = __doc__


def build(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    target = root / "candidates" / f"{args.set}_receipt.json"
    if target.exists() and (args.set == "formal" or not args.force):
        raise FileExistsError(f"candidates already built: {target}")
    generation = read_json(root / "generation" / args.set / "receipt.json")
    assert_sealed(generation, "generation receipt")
    if generation.get("generation_complete") is not True:
        raise ValueError("generation is not complete; rerun generate_exp74.py first")
    if args.set == "formal" and generation["generation_protocol_sha256"] != file_sha256(
            root / "frozen/generation_protocol.json"):
        raise ValueError("the formal generation did not run under the frozen generation protocol")
    entries = read_jsonl(root / "inputs" / f"{args.set}.jsonl")
    rows = []
    totals: dict[str, Any] = {"roots": 0, "candidates": 0, "chunks": 0,
                              "per_width": {str(w): {"distinct": 0, "excluded": {}} for w in WIDTHS}}
    for entry in entries:
        path = output_path(root, args.set, entry["file"])
        record = read_json(path)
        if record.get("root_id") != entry["root_id"] or record.get("state_sha256") != entry["state_sha256"]:
            raise ValueError(f"generation output does not match its root: {entry['root_id']}")
        candidates, excluded = build_beam_candidates(record["widths"])
        texts = [c["text"] for c in candidates]
        totals["roots"] += 1
        totals["candidates"] += len(candidates)
        totals["chunks"] += len(chunks(texts))
        for w in WIDTHS:
            totals["per_width"][str(w)]["distinct"] += len(width_candidates(candidates, w))
            for k, v in excluded.get(str(w), {}).items():
                totals["per_width"][str(w)]["excluded"][k] = totals["per_width"][str(w)]["excluded"].get(k, 0) + v
        rows.append({"root_id": entry["root_id"], "file": entry["file"], "excluded": excluded,
                     "candidates": candidates, "chunks": len(chunks(texts)),
                     "generation_output_sha256": file_sha256(path)})
    atomic_jsonl_dump(rows, root / "candidates" / f"{args.set}.jsonl")
    value = seal({
        "version": 1, "protocol_version": PROTOCOL_VERSION, "set": args.set, "rules": CANDIDATE_RULES,
        "chunk_size": CHUNK_SIZE, "blocked_substrings": list(BLOCKED_SUBSTRINGS), "widths": list(WIDTHS),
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
