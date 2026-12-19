"""Independent audit of an analyzed Exp69 stage.

The audit does not import analyze_exp69.py. From the sealed rows it recounts: the frame pairs
and their classes from the member keys; the qualified members from the replay rows; the job
accounting of the run; for every complete pair and key, the violating and the compared pairs in
the union of the continuation groups, with the textual keys of all states recomputed from the
printed states in the content store; and, for the formal stage, the confirmed violations. It
compares every count with the analysis.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from experiment69_protocol import (
    ARTIFACT_ROOT, PROTOCOL_VERSION, STAGES, VERSION, assert_sealed, atomic_json_dump, read_json, read_jsonl, seal,
)

GEN = re.compile(r"(?:(?:\?m\.|_uniq\.|_let_match\.|_match\.)\d+|✝\d*)")
SPACE = re.compile(r"[ \t]+")


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def canon(value: Any) -> str:
    return sha(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")))


def text_key(raw: str, goals: int) -> str:
    s = GEN.sub("<GEN>", raw.replace("\r\n", "\n").replace("\r", "\n").strip())
    norm = "\n".join(SPACE.sub(" ", line.strip()) for line in s.splitlines() if line.strip())
    return canon(["text", sha(norm), goals])


def load(root: Path, category: str, digest: str) -> str:
    return (root / "content_store" / category / digest[:2] / f"{digest}.txt").read_text(encoding="utf-8")


def audit(root: Path, stage: str) -> dict[str, Any]:
    analysis = read_json(root / "analysis" / stage / "summary.json")
    assert_sealed(analysis, f"Exp69 {stage} analysis")
    design = read_json(root / "frozen" / stage / "design.json")
    assert_sealed(design, f"Exp69 {stage} design")
    checks: dict[str, bool] = {"analysis_belongs_to_design": analysis["design_record_sha256"] == design["record_sha256"]}

    frame_roots = read_jsonl(root / "frame" / f"roots_{stage}.jsonl")
    members = {m["member_id"]: m for r in frame_roots for m in r["members"]}
    frame_pairs = read_jsonl(root / "frame" / f"pairs_{stage}.jsonl")
    ok_class = True
    for p in frame_pairs:
        a, b = members[p["a"]], members[p["b"]]
        t, s = a["key_text"] == b["key_text"], a["key_struct"] == b["key_struct"]
        expected = "both" if t and s else "text_only" if t else "struct_only" if s else None
        ok_class = ok_class and expected == p["class"]
    checks["frame_pair_classes_recomputed"] = ok_class

    replay_ok = {}
    for job in read_jsonl(root / "replay" / stage / "jobs.jsonl"):
        path = root / "replay" / stage / "rows" / f"{job['job_id']}.json"
        if not path.is_file():
            continue
        row = read_json(path)
        assert_sealed(row, "replay row")
        for b in row.get("branches") or []:
            m = members[b["member_id"]]
            end = b["branch"].get("endpoint") or {}
            replay_ok[b["member_id"]] = bool(b["branch"]["ok"] and end.get("key_text") == m["key_text"]
                                             and end.get("key_struct") == m["key_struct"])
    replay_rows = {m["member_id"]: m for m in read_jsonl(root / "replay" / stage / "members.jsonl")}
    checks["replay_qualification_consistent"] = all(
        (not v["qualified"]) or replay_ok.get(k) is True for k, v in replay_rows.items())

    plans = {p["member_id"]: p for p in read_jsonl(root / "frozen" / stage / "members.jsonl")}
    jobs = read_jsonl(root / "frozen" / stage / "jobs.jsonl")
    steps: dict[str, dict[str, Any]] = {}
    complete_members: set[str] = set()
    rows_present = rows_complete = 0
    textual_mismatch = 0
    for job in jobs:
        if job["order"] != "forward":
            continue
        path = root / "execution" / stage / "rows" / f"{job['job_id']}.json"
        if not path.is_file():
            continue
        row = read_json(path)
        assert_sealed(row, "run row")
        rows_present += 1
        rows_complete += row.get("complete") is True
        for b in row.get("branches") or []:
            mid = b["member_id"]
            m = members[mid]
            end = b["branch"].get("endpoint") or {}
            same = b["branch"]["ok"] and end.get("key_text") == m["key_text"] and end.get("key_struct") == m["key_struct"]
            got = {s["tactic"]: s for s in b["continuations"]}
            for s in got.values():
                e = s.get("endpoint")
                if s["ok"] and e and text_key(load(root, "state_raw", e["raw_state_sha256"]), e["goal_count"]) != e["key_text"]:
                    textual_mismatch += 1
            if b["continued"] and same and len(got) == len(plans[mid]["continuations"]):
                complete_members.add(mid)
                steps[mid] = got
    checks["forward_rows_present"] = rows_present == sum(j["order"] == "forward" for j in jobs)
    checks["textual_keys_recomputed"] = textual_mismatch == 0

    def violates(sa: dict[str, Any], sb: dict[str, Any], key: str) -> bool:
        if sa["ok"] != sb["ok"]:
            return True
        return bool(sa["ok"] and sa["endpoint"][f"key_{key}"] != sb["endpoint"][f"key_{key}"])

    counts: Counter = Counter()
    for p in read_jsonl(root / "frozen" / stage / "pairs.jsonl"):
        if p["a"] not in complete_members or p["b"] not in complete_members:
            continue
        keys = {"text_only": ["text"], "struct_only": ["struct"], "both": ["text", "struct"]}[p["class"]]
        if p.get("named_equal"):
            keys.append("named")
        common = [t for t in plans[p["a"]]["continuations"] if t in steps[p["b"]]]
        for key in keys:
            model = {"text": "model:text", "struct": "model:struct"}.get(key)
            chosen = []
            for t in common:
                la, lb = plans[p["a"]]["labels"][t], plans[p["b"]]["labels"][t]
                in_model = (model in la and model in lb) if model else (
                    any(x.startswith("model:") for x in la) and any(x.startswith("model:") for x in lb))
                if ("programs" in la and "programs" in lb) or in_model or ("names" in la and "names" in lb):
                    chosen.append(t)
            if not chosen:
                continue
            counts[(key, p["class"], "compared")] += 1
            counts[(key, p["class"], "violating")] += any(violates(steps[p["a"]][t], steps[p["b"]][t], key) for t in chosen)
    reported = {(c["key"], c["class"]): c for c in analysis["cells"] if c["group"] == "any"}
    same_counts = True
    for (key, cls, kind), n in counts.items():
        c = reported.get((key, cls))
        field = "compared_pairs" if kind == "compared" else "violating_pairs"
        same_counts = same_counts and c is not None and c[field] == n
    checks["violation_counts_reconstructed"] = same_counts and all(
        counts[(c["key"], c["class"], "compared")] == c["compared_pairs"] for c in reported.values() if c["class"] != "all")
    if stage == "formal":
        rows = read_jsonl(root / "analysis" / stage / "confirmation.jsonl")
        checks["confirmation_count_reconstructed"] = sum(r["confirmed"] for r in rows) == analysis["confirmation"]["confirmed"]
    else:
        checks["pilot_gate_recorded"] = analysis.get("pilot_go") is True
    passed = all(checks.values())
    value = seal({"version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage,
                  "analysis_record_sha256": analysis["record_sha256"], "checks": checks,
                  "reconstructed": {"|".join(k): v for k, v in sorted(counts.items())},
                  "textual_key_mismatches": textual_mismatch, "audit_passed": passed,
                  "next_step": "Export." if passed else "STOP; the audit failed."})
    atomic_json_dump(value, root / "audit" / stage / "summary.json")
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--stage", required=True, choices=STAGES)
    args = parser.parse_args()
    result = audit(Path(args.artifact_root).resolve(), args.stage)
    print(json.dumps({k: result[k] for k in ("stage", "checks", "audit_passed", "next_step")}, indent=2))
