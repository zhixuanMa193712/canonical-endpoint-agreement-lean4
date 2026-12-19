"""Rank the candidate roots of Exp72 from LeanDojo Benchmark 4 (random split, test set). Seconds; no Lean.

A theorem of the test set is a candidate when
- it is not one of the 192 theorems of the Exp62 frame (by file and full name),
- its proof is a tactic proof (LeanDojo traced at least one tactic), and
- its source file is in the traced mathlib4 checkout and its proof can be
  located there as a ``by`` block (experiment72_source.replace_proof), so a
  found proof can be recompiled.
Candidates are ranked by SHA-256 of (seed 720061, file, full name), and the
first 2,000 (in practice all) are written in rank order. qualify_exp72.py walks this list. The
frame is never overwritten.
"""
from __future__ import annotations

import argparse
import collections
import json
import zipfile
from pathlib import Path
from typing import Any

from experiment72_protocol import (
    ARTIFACT_ROOT, BENCHMARK_RELATIVE, BENCHMARK_SHA256, EXP62, MATHLIB_REPO, MZX_ROOT, PROTOCOL_VERSION,
    RANKED_CANDIDATES, SAMPLE_SEED, VERSION, atomic_json_dump, atomic_jsonl_dump, file_sha256, find_archive,
    json_sha256, seal, selection_key,
)
from experiment72_source import ProofLocationError, replace_proof


def exp62_theorems(archive_path: Path) -> set[tuple[str, str]]:
    with zipfile.ZipFile(archive_path) as archive:
        raw = archive.read(EXP62["prefix"] + "frozen/candidate_frame.jsonl").decode("utf-8")
    rows = [json.loads(line) for line in raw.splitlines() if line.strip()]
    if len(rows) != EXP62["frame_rows"]:
        raise ValueError(f"the Exp62 frame has {len(rows)} rows, expected {EXP62['frame_rows']}")
    return {(str(r["file_path"]), str(r["full_name"])) for r in rows}


def build(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    receipt_path = root / "frame/receipt.json"
    if receipt_path.exists():
        raise FileExistsError(f"the Exp72 frame already exists: {receipt_path}")
    benchmark_path = Path(args.benchmark or MZX_ROOT / BENCHMARK_RELATIVE)
    if file_sha256(benchmark_path) != BENCHMARK_SHA256:
        raise ValueError(f"LeanDojo Benchmark 4 random/test changed or missing: {benchmark_path}")
    archive = find_archive(EXP62["results_name"], args.exp62_results)
    if file_sha256(archive) != EXP62["results_sha256"]:
        raise ValueError(f"not the Exp62 fix1 results archive: {archive}")
    excluded_theorems = exp62_theorems(archive)
    benchmark = json.loads(benchmark_path.read_text(encoding="utf-8"))
    repo = Path(MATHLIB_REPO).expanduser().resolve()
    reasons: collections.Counter[str] = collections.Counter()
    candidates = []
    sources: dict[str, str | None] = {}
    seen: set[tuple[str, str]] = set()
    for index, row in enumerate(benchmark):
        name = (str(row["file_path"]), str(row["full_name"]))
        if name in seen:
            reasons["duplicate_in_benchmark"] += 1
            continue
        seen.add(name)
        if name in excluded_theorems:
            reasons["in_exp62_frame"] += 1
            continue
        tactics = [str(t["tactic"]) for t in row.get("traced_tactics") or []]
        if not tactics:
            reasons["no_traced_tactic"] += 1
            continue
        if name[0] not in sources:
            path = repo / name[0]
            sources[name[0]] = path.read_text(encoding="utf-8") if path.is_file() else None
        text = sources[name[0]]
        if text is None:
            reasons["source_file_missing"] += 1
            continue
        try:
            replace_proof(text, row["start"], row["end"], tactics, name[1])
        except ProofLocationError:
            reasons["proof_not_a_located_by_block"] += 1
            continue
        candidates.append({
            "selection_key": selection_key(SAMPLE_SEED, name[0], name[1]),
            "target_id": json_sha256(["exp72", name[0], name[1]])[:24],
            "theorem_id": f"{name[0]}::{name[1]}", "file_path": name[0], "full_name": name[1],
            "benchmark_source_index": index, "benchmark_row_sha256": json_sha256(row),
            "benchmark_start": row["start"], "benchmark_end": row["end"],
            "traced_tactics": len(tactics), "source_sha256": file_sha256(repo / name[0]),
        })
    candidates.sort(key=lambda r: r["selection_key"])
    ranked = [dict(r, rank=i + 1) for i, r in enumerate(candidates[:RANKED_CANDIDATES])]
    out = root / "frame/ranked.jsonl"
    if out.exists():
        raise FileExistsError(out)
    atomic_jsonl_dump([seal(dict(r, version=VERSION, protocol_version=PROTOCOL_VERSION)) for r in ranked], out)
    value = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION, "benchmark_sha256": BENCHMARK_SHA256,
        "exp62_results": {"name": EXP62["results_name"], "sha256": EXP62["results_sha256"]},
        "benchmark_rows": len(benchmark), "candidates": len(candidates), "ranked": len(ranked),
        "left_out": dict(sorted(reasons.items())), "sample_seed": SAMPLE_SEED,
        "ranked_sha256": file_sha256(out), "lean_executed": False,
    })
    atomic_json_dump(value, receipt_path)
    print(json.dumps({k: value[k] for k in ("benchmark_rows", "candidates", "ranked", "left_out", "ranked_sha256")},
                     indent=2))
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--benchmark", help="default MZX/" + str(BENCHMARK_RELATIVE))
    parser.add_argument("--exp62-results", help="default MZX/exports/ or MZX/" + EXP62["results_name"])
    build(parser.parse_args())
