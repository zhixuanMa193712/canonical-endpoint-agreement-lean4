"""Build the Exp68 roots from the Exp62 fix1 results archive. No Lean is run.

Formal roots, in this order:
- the 64 confirmation roots of Exp62 (set exp62_confirmation), as Exp62 froze them;
- the 29 confirmation-frame roots that passed Exp62 qualification but were not
  among the first 32 per stratum (set exp62_unused_qualified), built from their
  frame row and qualification receipt exactly as Exp62 built its targets.
Pilot roots: the first two Exp62 pilot roots of each stratum, which are in no
formal set. Every root also carries its declaration range from LeanDojo
Benchmark 4 for the recompilation.
"""
from __future__ import annotations

import argparse
import json
import zipfile
from pathlib import Path
from typing import Any

from experiment68_protocol import (
    ARTIFACT_ROOT, BENCHMARK_RELATIVE, BENCHMARK_SHA256, EXP62, EXPECTED_ROOTS, MZX_ROOT, PILOT_ROOTS_PER_STRATUM,
    PROTOCOL_VERSION, SETS, STRATA, VERSION, assert_sealed, atomic_json_dump, atomic_jsonl_dump, file_sha256,
    find_archive, json_sha256, seal,
)


def read_member(archive: zipfile.ZipFile, name: str) -> bytes:
    return archive.read(EXP62["prefix"] + name)


def jsonl_member(archive: zipfile.ZipFile, name: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in read_member(archive, name).decode("utf-8").splitlines() if line.strip()]


def witness_map(receipt: dict[str, Any]) -> dict[str, str]:
    """As Exp62 freeze_experiment62_phase.select_targets."""
    mapping: dict[str, str] = {}
    for step in receipt["live_witness_steps"]:
        key, tactic = str(step["before_endpoint_key"]), str(step["tactic"])
        if key in mapping and mapping[key] != tactic:
            raise ValueError("one live witness endpoint has two registered next tactics")
        mapping[key] = tactic
    return mapping


def exp68_target(exp62_target: dict[str, Any], set_name: str, rank: int, benchmark: list[dict[str, Any]],
                 receipt_sha: str, frame_record_sha: str, exp62_target_sha: str | None) -> dict[str, Any]:
    row = benchmark[exp62_target["benchmark_source_index"]]
    if json_sha256(row) != exp62_target["benchmark_row_sha256"]:
        raise ValueError(f"benchmark row changed for {exp62_target['target_id']}")
    if row["full_name"] != exp62_target["full_name"] or row["file_path"] != exp62_target["file_path"]:
        raise ValueError(f"benchmark row does not name {exp62_target['target_id']}")
    if json_sha256(exp62_target["candidate_panel"]) != exp62_target["candidate_panel_sha256"]:
        raise ValueError(f"candidate panel changed for {exp62_target['target_id']}")
    value = {k: v for k, v in exp62_target.items() if k not in ("record_sha256", "protocol_version", "version")}
    value.update({
        "version": VERSION,
        "protocol_version": PROTOCOL_VERSION,
        "exp62_protocol_version": exp62_target["protocol_version"],
        "exp62_frame_record_sha256": frame_record_sha,
        "exp62_target_record_sha256": exp62_target_sha,
        "exp62_qualification_receipt_sha256": receipt_sha,
        "set": set_name,
        "set_rank_within_stratum": rank,
        "benchmark_start": row["start"],
        "benchmark_end": row["end"],
    })
    return seal(value)


def build(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    out = root / "frame"
    if (out / "receipt.json").exists():
        raise FileExistsError(f"the Exp68 frame was already built: {out}")
    archive_path = find_archive(EXP62["results_name"], args.exp62_results)
    if file_sha256(archive_path) != EXP62["results_sha256"]:
        raise ValueError(f"not the Exp62 fix1 results archive: {archive_path}")
    benchmark_path = Path(args.benchmark or MZX_ROOT / BENCHMARK_RELATIVE)
    if file_sha256(benchmark_path) != BENCHMARK_SHA256:
        raise ValueError(f"LeanDojo Benchmark 4 random/test changed or missing: {benchmark_path}")
    benchmark = json.loads(benchmark_path.read_text(encoding="utf-8"))
    with zipfile.ZipFile(archive_path) as archive:
        frame = jsonl_member(archive, "frozen/candidate_frame.jsonl")
        confirmation = jsonl_member(archive, "confirmation/frozen/targets.jsonl")
        pilot = jsonl_member(archive, "pilot/frozen/targets.jsonl")
        receipt_bytes = {row["target_id"]: read_member(archive, f"qualification/receipts/{row['target_id']}.json")
                         for row in frame}
    receipts = {k: json.loads(v.decode("utf-8")) for k, v in receipt_bytes.items()}
    for target_id, receipt in receipts.items():
        assert_sealed(receipt, f"Exp62 qualification {target_id}")
    by_id = {row["target_id"]: row for row in frame}
    for row in frame:
        assert_sealed(row, f"Exp62 frame {row['target_id']}")
        if receipts[row["target_id"]]["target_record_sha256"] != row["record_sha256"]:
            raise ValueError("Exp62 qualification-to-frame identity changed")
    receipt_dir = out / "exp62_receipts"
    for target_id, data in receipt_bytes.items():
        path = receipt_dir / f"{target_id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    sha = {k: file_sha256(receipt_dir / f"{k}.json") for k in receipt_bytes}

    formal: list[dict[str, Any]] = []
    used = {row["target_id"] for row in confirmation}
    for stratum in STRATA:
        rows = sorted((r for r in confirmation if r["stratum"] == stratum), key=lambda r: r["phase_rank_within_stratum"])
        for rank, row in enumerate(rows, start=1):
            assert_sealed(row, f"Exp62 confirmation target {row['target_id']}")
            formal.append(exp68_target(row, "exp62_confirmation", rank, benchmark, sha[row["target_id"]],
                                       by_id[row["target_id"]]["record_sha256"], row["record_sha256"]))
    for stratum in STRATA:
        passing = sorted((r for r in frame if r["role"] == "confirmation" and r["stratum"] == stratum
                          and receipts[r["target_id"]].get("qualification_gate") is True),
                         key=lambda r: r["role_rank_within_stratum"])
        if [r["target_id"] for r in passing[:32]] != [r["target_id"] for r in sorted(
                (c for c in confirmation if c["stratum"] == stratum), key=lambda c: c["phase_rank_within_stratum"])]:
            raise ValueError("the Exp62 confirmation roots are not the first 32 qualified roots")
        for rank, row in enumerate((r for r in passing if r["target_id"] not in used), start=1):
            receipt = receipts[row["target_id"]]
            mapping = witness_map(receipt)
            value = dict(row)
            value.update({
                "qualification_receipt": f"exp62:{EXP62['prefix']}qualification/receipts/{row['target_id']}.json",
                "qualification_receipt_sha256": sha[row["target_id"]],
                "live_initial_endpoint_key": receipt["initial_endpoint_key"],
                "live_witness_next_tactic_by_endpoint": mapping,
                "live_witness_map_sha256": json_sha256(mapping),
                "phase": "exp68_unused",
                "phase_rank_within_stratum": rank,
            })
            formal.append(exp68_target(value, "exp62_unused_qualified", rank, benchmark, sha[row["target_id"]],
                                       row["record_sha256"], None))
    counts = {s: {st: sum(t["set"] == s and t["stratum"] == st for t in formal) for st in STRATA} for s in SETS}
    if counts != EXPECTED_ROOTS:
        raise ValueError(f"unexpected root counts {counts}")
    pilot_targets = []
    for stratum in STRATA:
        rows = sorted((r for r in pilot if r["stratum"] == stratum), key=lambda r: r["phase_rank_within_stratum"])
        for rank, row in enumerate(rows[:PILOT_ROOTS_PER_STRATUM], start=1):
            assert_sealed(row, f"Exp62 pilot target {row['target_id']}")
            pilot_targets.append(exp68_target(row, "pilot", rank, benchmark, sha[row["target_id"]],
                                              by_id[row["target_id"]]["record_sha256"], row["record_sha256"]))
    if {t["target_id"] for t in pilot_targets} & {t["target_id"] for t in formal}:
        raise ValueError("a pilot root is also a formal root")
    for t in pilot_targets + formal:
        if t["exp62_frame_record_sha256"] != receipts[t["target_id"]]["target_record_sha256"]:
            raise ValueError("frame identity")
    atomic_jsonl_dump(formal, out / "targets_formal.jsonl")
    atomic_jsonl_dump(pilot_targets, out / "targets_pilot.jsonl")
    value = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION,
        "exp62_results": {"name": archive_path.name, "sha256": EXP62["results_sha256"]},
        "benchmark_sha256": BENCHMARK_SHA256,
        "formal_roots": len(formal), "pilot_roots": len(pilot_targets), "roots_by_set_and_stratum": counts,
        "targets_formal_sha256": file_sha256(out / "targets_formal.jsonl"),
        "targets_pilot_sha256": file_sha256(out / "targets_pilot.jsonl"),
        "exp62_receipts": len(sha),
        "lean_executed": False,
    })
    atomic_json_dump(value, out / "receipt.json")
    print(json.dumps({k: value[k] for k in ("formal_roots", "pilot_roots", "roots_by_set_and_stratum",
                                            "targets_formal_sha256")}, indent=2))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--exp62-results", help="default MZX/exports/ or MZX/" + EXP62["results_name"])
    parser.add_argument("--benchmark", help="default MZX/" + str(BENCHMARK_RELATIVE))
    return parser.parse_args()


if __name__ == "__main__":
    build(parse_args())
