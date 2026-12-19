"""Independent audit of Exp67. Imports nothing from the pipeline.

The audit checks the seals, the code locks and the frozen files, derives the
candidates again from the formal samples, checks that every chunk of every
candidate list was executed or recorded as interrupted, re-derives the strict
outcome of every branch, checks the content store, recounts the primary
measures with its own code, and compares them with analysis/summary.json.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

EXP65_WORKER = "0412ad1a87c8cf5a3ef5fd7936e866fab3a82b089e1ecdb7b0baf65592e67c76"  # version 2 (fix1)
MODELS = ["bfs_prover_v2_7b", "reprover_byt5_small"]
BLOCKED = ["run_tac", "run_cmd", "run_elab", "#eval", "#exit", "IO.Process", "IO.FS", "unsafe"]
CHUNK = 32
TOP = 16


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def canonical(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def sealed(value) -> bool:
    return sha_bytes(canonical({k: v for k, v in value.items() if k != "record_sha256"})) == value.get("record_sha256")


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def jsonl(path: Path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def head_of(tactic: str) -> str:
    text = tactic.strip()
    if not text:
        return "<empty>"
    return re.split(r"[\s\[({|;]+", text, maxsplit=1)[0] or "<empty>"


def strictly_ok(branch) -> bool:
    lenient, strict = branch["lenient"], branch["strict"]
    if not lenient.get("executable"):
        return False
    if strict.get("threw") is not False or strict.get("goalCount") is None:
        return False
    if (strict.get("errorMessages") or 0) > 0 or strict.get("proofHasSorry") is not False:
        return False
    if strict.get("selfReference") is not False or strict.get("recursiveSelfUse") is not False:
        return False
    if strict["goalCount"] == 0 and strict.get("kernelOk") is not True:
        return False
    return True


def derive_candidates(samples):
    groups, order = {}, []
    for s in samples:
        text = s["text"].strip()
        if not text or any(b in text for b in BLOCKED):
            continue
        key = " ".join(text.split())
        if key not in groups:
            groups[key] = {"text": text, "count": 0, "first": s["index"]}
            order.append(key)
        groups[key]["count"] += 1
    ranked = sorted(order, key=lambda k: (-groups[k]["count"], groups[k]["first"]))[:TOP]
    return [(groups[k]["text"], groups[k]["count"], k in ranked) for k in sorted(order, key=lambda k: groups[k]["first"])]


def audit(root: Path) -> dict:
    checks = {}
    protocol = load(root / "frozen/protocol.json")
    checks["protocol_seal"] = sealed(protocol)
    package = Path(__file__).resolve().parent
    checks["code_locks"] = all((package / e["path"]).is_file() and sha_file(package / e["path"]) == e["sha256"]
                               for e in protocol["implementation_locks"])
    checks["measurement_worker_is_exp65"] = sha_file(package / "Experiment65StrictWorker.lean") == EXP65_WORKER
    checks["frozen_files"] = all(sha_file(root / r) == s for r, s in protocol["frozen_files"].items())
    generation_protocol = load(root / "frozen/generation_protocol.json")
    checks["generation_protocol_seal"] = sealed(generation_protocol) and all(
        sha_file(package / e["path"]) == e["sha256"] for e in generation_protocol["generation_locks"])
    entries = jsonl(root / "inputs/formal.jsonl")
    files = {e["root_id"]: e["file"] for e in entries}
    candidate_rows = jsonl(root / "candidates/formal.jsonl")
    mismatched = []
    for c in candidate_rows:
        record = load(root / "generation/formal" / c["model"] / f"{files[c['root_id']]}.json")
        derived = derive_candidates(record.get("samples", []))
        mine = [(x["text"], x["count"], x["top16"]) for x in c["candidates"]]
        if derived != mine or c["chunks"] != (len(mine) + CHUNK - 1) // CHUNK:
            mismatched.append((c["root_id"], c["model"]))
    checks["candidates_rederived"] = not mismatched
    rows, uncovered, seal_failures, strict_mismatch, store_missing = {}, [], [], [], []
    for c in candidate_rows:
        texts = [x["text"] for x in c["candidates"]]
        for k in range(c["chunks"]):
            tail = Path(c["model"]) / f"{files[c['root_id']]}.c{k}.json"
            p = root / "execution/rows" / tail
            if not p.is_file():
                if not (root / "execution/interrupted" / tail).is_file():
                    uncovered.append(str(tail))
                continue
            row = load(p)
            if not sealed(row):
                seal_failures.append(str(tail))
            if row["candidate_order"] != texts[k * CHUNK:(k + 1) * CHUNK]:
                uncovered.append(str(tail) + " (wrong candidates)")
            for b in [row.get("authored"), *row.get("branches", [])]:
                if not b:
                    continue
                if strictly_ok(b) != b["strict_success"]:
                    strict_mismatch.append((str(tail), b["tactic"]))
                for part in ("lenient", "strict"):
                    end = b[part].get("endpoint")
                    if end:
                        for kind, sha in (("endpoint_raw", end["raw_state_sha256"]),
                                          ("endpoint_struct", end["struct_state_sha256"])):
                            f = root / "content_store" / kind / sha[:2] / f"{sha}.txt"
                            if not f.is_file() or sha_file(f) != sha:
                                store_missing.append((str(tail), b["tactic"], kind))
            rows[(c["root_id"], c["model"], k)] = row
    checks["every_chunk_accounted_for"] = not uncovered
    checks["row_seals"] = not seal_failures
    checks["strict_rule_rederived"] = not strict_mismatch
    checks["content_store"] = not store_missing
    summary = load(root / "analysis/summary.json")
    by_entry = {e["root_id"]: e for e in entries}
    recount, disagreements = {}, []
    for frame in ("case_series", "strict_frame"):
        cells = {(s["model"], s["arm"], s["criterion"], s["representation"]): s for s in summary[frame]["summaries"]}
        for model in MODELS:
            for arm in ("start", "middle"):
                for rep in ("text", "struct"):
                    n = sum_k = sum_u = nt = 0
                    for c in candidate_rows:
                        e = by_entry[c["root_id"]]
                        if c["model"] != model or e["frame"] != frame or e["arm"] != arm or c["chunks"] == 0:
                            continue
                        chunk_rows = [rows.get((c["root_id"], model, k)) for k in range(c["chunks"])]
                        if not all(r is not None and r.get("strict_evaluable") is True for r in chunk_rows):
                            continue
                        if len({json.dumps(r["initial_endpoint"], sort_keys=True) for r in chunk_rows}) > 1:
                            continue
                        initial = chunk_rows[0]["initial_endpoint"]["key_" + rep]
                        ends, goals = defaultdict(int), {}
                        for r in chunk_rows:
                            for b in r["branches"]:
                                end = b["strict"].get("endpoint")
                                if not strictly_ok(b) or not end or end["key_" + rep] == initial:
                                    continue
                                ends[end["key_" + rep]] += 1
                                goals[end["key_" + rep]] = end["goal_count"]
                        n += 1
                        sum_k += sum(v for key, v in ends.items() if goals[key] > 0)
                        sum_u += sum(1 for key in ends if goals[key] > 0)
                        nt += any(v >= 2 and goals[key] > 0 for key, v in ends.items())
                    key = f"{frame}|{model}|{arm}|{rep}"
                    recount[key] = {"roots_with_candidates": n, "k": sum_k, "u": sum_u, "nonterminal_positive": nt}
                    s = cells[(model, arm, "strict", rep)]
                    with_candidates = s["roots"] - s["roots_without_candidates"]
                    analysis = None if not s["roots"] else (
                        with_candidates, round(s["mean_k"] * s["roots"]), round(s["mean_u"] * s["roots"]),
                        round(s["nonterminal_positive_pooled"] * s["roots"]))
                    if (analysis or (0, 0, 0, 0)) != (n, sum_k, sum_u, nt):
                        disagreements.append({"cell": key, "analysis": analysis, "audit": [n, sum_k, sum_u, nt]})
    checks["primary_counts_match"] = not disagreements
    value = {"checks": checks, "audit_passed": all(checks.values()), "rows_audited": len(rows),
             "candidate_mismatches": mismatched[:50], "uncovered_chunks": uncovered[:50],
             "seal_failures": seal_failures[:50], "strict_rule_mismatches": strict_mismatch[:50],
             "content_store_missing": store_missing[:50], "primary_recount": recount,
             "disagreements": disagreements}
    value["record_sha256"] = sha_bytes(canonical(value))
    out = root / "audit/audit.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"audit_passed": value["audit_passed"], "checks": checks}, indent=2))
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", required=True)
    result = audit(Path(parser.parse_args().artifact_root).resolve())
    sys.exit(0 if result["audit_passed"] else 2)
