"""Independent audit of the analyzed Exp74 root.

The audit recounts from the raw files with its own code and compares with the
analysis. It does not import analyze_exp74.py or the candidate functions of
experiment74_protocol.py.

- Candidates. The candidate list of every root is rebuilt from the six beam
  outputs with the audit's own statement of the rule, and must equal the
  frozen list; every generation output has the SHA-256 the candidates record.
- Rows. Every chunk of every root has a sealed row or an interruption record;
  every row holds the frozen candidates of its chunk in order.
- Measures. For every width, the number of roots, the mean number of
  candidates and the repository-mean nonterminal positive rate under the
  strict rule are recomputed for both frames, all three arms and the three
  representations, and compared with the analysis.

Correction fix1 (see experiment74_fix1.py). The audit runs on the fix1 root.
It checks the frozen locks and the fix1 code locks, and that every file copied
from the first root still has the SHA-256 of the receipt, in the fix1 root and
in the first root.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean
from typing import Any

from experiment74_fix1 import FIX1_ROOT, check_fix1_root, copies_unchanged
from experiment74_protocol import (
    FRAMES, PROTOCOL_VERSION, WIDTHS, assert_sealed, atomic_json_dump, file_sha256, read_json,
    read_jsonl, seal,
)

BLOCKED = ("run_tac", "run_cmd", "run_elab", "#eval", "#exit", "IO.Process", "IO.FS", "unsafe")
CHUNK = 32
ARMS = ("start", "middle", "all")


def own_candidates(widths: dict[str, Any]) -> list[dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for width in sorted(WIDTHS, reverse=True):
        seen: set[str] = set()
        for rank, text in enumerate((widths.get(str(width)) or {}).get("texts") or []):
            text = str(text)
            if not text.strip() or any(b in text.strip() for b in BLOCKED):
                continue
            key = " ".join(text.split())
            if key not in out:
                out[key] = {"text": text.strip(), "key": key, "order": len(out), "ranks": {}}
            if key not in seen:
                seen.add(key)
                out[key]["ranks"][str(width)] = rank
    return list(out.values())


def own_key(end: dict[str, Any], rep: str) -> str:
    return json.dumps([end["key_text"], end["key_struct"]]) if rep == "both" else end[f"key_{rep}"]


def own_positive(branches: list[dict[str, Any]], initial: dict[str, Any], rep: str) -> bool:
    seen: dict[str, int] = defaultdict(int)
    for b in branches:
        end = b["strict"].get("endpoint")
        if not b["strict_success"] or end is None or end["goal_count"] == 0:
            continue
        if own_key(end, rep) == own_key(initial, rep):
            continue
        seen[own_key(end, rep)] += 1
    return any(v >= 2 for v in seen.values())


def audit(root: Path) -> dict[str, Any]:
    protocol = read_json(root / "frozen/protocol.json")
    assert_sealed(protocol, "Exp74 protocol")
    receipt = check_fix1_root(root, deep=False)
    analysis = read_json(root / "analysis/summary.json")
    assert_sealed(analysis, "Exp74 analysis")
    changed_here = copies_unchanged(root, receipt)
    changed_there = copies_unchanged(root, receipt, Path(receipt["predecessor_root"]))
    checks: dict[str, bool] = {
        "frozen_files_unchanged": all(file_sha256(root / rel) == sha for rel, sha in protocol["frozen_files"].items()),
        "analysis_belongs_to_protocol": analysis["protocol_sha256"] == file_sha256(root / "frozen/protocol.json"),
        "analysis_belongs_to_fix1_root": analysis.get("fix1_receipt_sha256") == file_sha256(root / "fix/fix1_receipt.json"),
        "fix1_copies_unchanged": not changed_here,
        "fix1_copies_equal_first_root": not changed_there,
    }
    entries = read_jsonl(root / "inputs/formal.jsonl")
    candidate_rows = {r["root_id"]: r for r in read_jsonl(root / "candidates/formal.jsonl")}
    candidates_ok, problems = True, []
    problems += [f"copied file changed in the fix1 root: {x}" for x in changed_here[:10]]
    problems += [f"copied file differs from the first root: {x}" for x in changed_there[:10]]
    records = []
    for entry in entries:
        crow = candidate_rows.get(entry["root_id"])
        gen_path = root / "generation/formal" / f"{entry['file']}.json"
        if crow is None or not gen_path.is_file() or file_sha256(gen_path) != crow["generation_output_sha256"]:
            candidates_ok = False
            problems.append(f"{entry['root_id']}: generation output or candidates missing")
            continue
        mine = own_candidates(read_json(gen_path)["widths"])
        if [(c["text"], c["ranks"]) for c in mine] != [(c["text"], c["ranks"]) for c in crow["candidates"]]:
            candidates_ok = False
            problems.append(f"{entry['root_id']}: candidates differ from the rule")
        texts = [c["text"] for c in crow["candidates"]]
        chunks = [texts[i:i + CHUNK] for i in range(0, len(texts), CHUNK)]
        rows = []
        for k, chunk in enumerate(chunks):
            tail = Path("reprover_byt5_small") / f"{entry['file']}.c{k}.json"
            row_path = root / "execution/rows" / tail
            if row_path.is_file():
                row = read_json(row_path)
                assert_sealed(row, f"row {tail}")
                if row["candidate_order"] != chunk or row["root_id"] != entry["root_id"]:
                    candidates_ok = False
                    problems.append(f"{tail}: row does not hold its chunk")
                rows.append(row)
            elif (root / "execution/interrupted" / tail).is_file():
                rows.append(None)
            else:
                candidates_ok = False
                problems.append(f"{tail}: neither a row nor an interruption")
                rows.append(None)
        records.append((entry, crow, rows))
    checks["candidates_and_rows_consistent"] = candidates_ok

    recount: dict[str, Any] = {}
    matches = True
    reported = {(f, s["source"], s["arm"], s["criterion"], s["representation"]): s
                for f in FRAMES for s in analysis[f]["summaries"]}
    for frame in FRAMES:
        for arm in ARMS:
            for rep in ("text", "struct", "both"):
                for width in WIDTHS:
                    by_slug: dict[str, list[float]] = defaultdict(list)
                    bs = []
                    for entry, crow, rows in records:
                        if entry["frame"] != frame or (arm != "all" and entry["arm"] != arm):
                            continue
                        if not rows or any(r is None or r.get("strict_evaluable") is not True for r in rows):
                            continue
                        initials = {json.dumps(r["initial_endpoint"], sort_keys=True) for r in rows}
                        if len(initials) != 1:
                            continue
                        by_text = {b["tactic"]: b for r in rows for b in r["branches"]}
                        mine = sorted((c for c in crow["candidates"] if str(width) in c["ranks"]),
                                      key=lambda c: c["ranks"][str(width)])
                        branches = [by_text[c["text"]] for c in mine if c["text"] in by_text]
                        if len(branches) != len(mine):
                            continue
                        by_slug[entry["slug"]].append(float(own_positive(branches, rows[0]["initial_endpoint"], rep)))
                        bs.append(len(mine))
                    rate = mean(mean(v) for v in by_slug.values()) if by_slug else None
                    value = {"roots": len(bs), "mean_b": mean(bs) if bs else None, "nonterminal_positive": rate}
                    recount[f"{frame}|{arm}|{rep}|{width}"] = value
                    other = reported.get((frame, str(width), arm, "strict", rep))
                    if other is None or other["roots"] != value["roots"] or (
                            (rate is None) != (other["nonterminal_positive_repository_mean"] is None)) or (
                            rate is not None and abs(rate - other["nonterminal_positive_repository_mean"]) > 1e-12):
                        matches = False
    checks["measures_reconstructed"] = matches
    passed = all(checks.values())
    value = seal({"version": 1, "protocol_version": PROTOCOL_VERSION, "checks": checks, "problems": problems[:50],
                  "recount": recount, "audit_passed": passed,
                  "analysis_sha256": file_sha256(root / "analysis/summary.json"),
                  "next_step": "Export." if passed else "STOP; the audit failed."})
    atomic_json_dump(value, root / "audit/audit.json")
    print(json.dumps({k: value[k] for k in ("checks", "problems", "audit_passed", "next_step")}, indent=2))
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(FIX1_ROOT))
    audit(Path(parser.parse_args().artifact_root).resolve())
