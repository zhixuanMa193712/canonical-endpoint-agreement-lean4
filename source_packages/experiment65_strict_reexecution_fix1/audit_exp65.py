"""Independent audit of Exp65. Imports nothing from the pipeline.

The audit re-derives the strict outcome of every branch from the recorded
fields, checks the row seals and the content store, recomputes the primary
counts with its own witness code, and compares them with analysis/summary.json.

For correction fix1 it also checks that the protocol names the first root's
protocol and measurement program version 2, and that the comparison with the
first root found only the differences the correction allows.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

FIRST_ROOT_PROTOCOL = "e0996d705515728ddd58d300f8c40861d1219bdf285f1e7198ee14b94076537a"
WORKER_V1 = "1cc8753ce189149f22f4acfe1d491809020c9cbf481197f199b0af581173d80b"
WORKER_V2 = "0412ad1a87c8cf5a3ef5fd7936e866fab3a82b089e1ecdb7b0baf65592e67c76"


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


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def head_of(tactic: str) -> str:
    text = tactic.strip()
    if not text:
        return "<empty>"
    return re.split(r"[\s\[({|;]+", text, maxsplit=1)[0] or "<empty>"


GROUPS = {"simp": "s", "simpa": "s", "simp_all": "s", "aesop": "a", "aesop?": "a", "ring": "r", "ring_nf": "r"}
SUGGESTIONS = {"exact?", "aesop?"}


def dedup(order):
    kept, used = [], set()
    for t in order:
        if t in SUGGESTIONS:
            continue
        g = GROUPS.get(t, t)
        if g not in used:
            used.add(g)
            kept.append(t)
    return kept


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


def flags(row, criterion, view, rep):
    allowed = set(dedup(row["candidate_order"]) if view == "dedup" else row["candidate_order"])
    start = row["initial_endpoint"]["key_" + rep]
    buckets = defaultdict(set)
    goals = {}
    for b in row["branches"]:
        if b["tactic"] not in allowed:
            continue
        if criterion == "strict":
            ok, end = strictly_ok(b), b["strict"].get("endpoint")
        else:
            ok, end = b["lenient"].get("executable"), b["lenient"].get("endpoint")
        if not ok or not end or end["key_" + rep] == start:
            continue
        buckets[end["key_" + rep]].add(head_of(b["tactic"]))
        goals[end["key_" + rep]] = end["goal_count"]
    pos = any(len(h) > 1 for h in buckets.values())
    nt = any(len(h) > 1 and goals[k] > 0 for k, h in buckets.items())
    return pos, nt


def audit(root: Path) -> dict:
    checks = {}
    protocol_path = root / "frozen/protocol.json"
    protocol = load(protocol_path)
    body = {k: v for k, v in protocol.items() if k != "record_sha256"}
    checks["protocol_seal"] = sha_bytes(canonical(body)) == protocol.get("record_sha256")
    package = Path(__file__).resolve().parent
    checks["code_locks"] = all(
        (package / e["path"]).is_file() and sha_file(package / e["path"]) == e["sha256"]
        for e in protocol["implementation_locks"])
    checks["frame_files"] = all(sha_file(root / "frame" / n) == s for n, s in protocol["frame_files"].items())
    fix = protocol.get("fix") or {}
    checks["fix1_protocol"] = (fix.get("predecessor_protocol_sha256") == FIRST_ROOT_PROTOCOL
                               and fix.get("predecessor_worker_sha256") == WORKER_V1
                               and fix.get("worker_sha256") == WORKER_V2
                               and sha_file(package / "Experiment65StrictWorker.lean") == WORKER_V2)
    comparison_path = root / "comparison/fix1_comparison.json"
    fix1_comparison = load(comparison_path) if comparison_path.is_file() else {}
    checks["fix1_only_expected_differences"] = (
        bool(fix1_comparison)
        and sha_bytes(canonical({k: v for k, v in fix1_comparison.items() if k != "record_sha256"}))
        == fix1_comparison.get("record_sha256")
        and fix1_comparison.get("fix1_protocol_sha256") == sha_file(protocol_path)
        and fix1_comparison.get("only_expected_differences") is True)
    roots = load(root / "frame/roots.json")
    rows, seal_failures, strict_mismatch, store_missing = {}, [], [], []
    for r in roots:
        p = root / "execution/rows" / r["frame"] / r["slug"].replace("/", "__") / f"{r['rid']}.json"
        if not p.is_file():
            continue
        row = load(p)
        body = {k: v for k, v in row.items() if k != "record_sha256"}
        if sha_bytes(canonical(body)) != row.get("record_sha256"):
            seal_failures.append(r["root_id"])
        for b in [row.get("authored"), *row.get("branches", [])]:
            if not b:
                continue
            if strictly_ok(b) != b["strict_success"]:
                strict_mismatch.append((r["root_id"], b["tactic"]))
            for part in ("lenient", "strict"):
                end = b[part].get("endpoint")
                if end:
                    for kind, sha in (("endpoint_raw", end["raw_state_sha256"]),
                                      ("endpoint_struct", end["struct_state_sha256"])):
                        f = root / "content_store" / kind / sha[:2] / f"{sha}.txt"
                        if not f.is_file() or sha_file(f) != sha:
                            store_missing.append((r["root_id"], b["tactic"], kind))
        rows[r["root_id"]] = (r, row)
    checks["row_seals"] = not seal_failures
    checks["strict_rule_rederived"] = not strict_mismatch
    checks["content_store"] = not store_missing
    summary_path = root / "analysis/summary.json"
    recount, disagreements = {}, []
    if summary_path.is_file():
        summary = load(summary_path)
        for frame in ("case_series", "strict_frame"):
            cells = {(c["criterion"], c["view"], c["representation"], c["label"]): c
                     for c in summary[frame]["cells"]}
            for criterion in ("lenient", "strict"):
                for view in ("full", "dedup"):
                    for rep in ("text", "struct"):
                        n = pos = nt = 0
                        for r, row in rows.values():
                            if r["frame"] != frame:
                                continue
                            ok = row.get("strict_evaluable") if criterion == "strict" else row.get("worker_ok")
                            if not ok:
                                continue
                            p, q = flags(row, criterion, view, rep)
                            n, pos, nt = n + 1, pos + p, nt + q
                        key = f"{frame}|{criterion}|{view}|{rep}"
                        recount[key] = {"roots": n, "positive": pos, "nonterminal": nt}
                        cell = cells[(criterion, view, rep, "head")]
                        if (cell["roots"], cell["positive"], cell["nonterminal"]) != (n, pos, nt):
                            disagreements.append({"cell": key, "analysis": [cell["roots"], cell["positive"],
                                                                            cell["nonterminal"]],
                                                  "audit": [n, pos, nt]})
        checks["primary_counts_match"] = not disagreements
    else:
        checks["primary_counts_match"] = False
    comparison = root / "comparison/reference_comparison.json"
    checks["reproduction_gate"] = comparison.is_file() and load(comparison).get("reproduction_gate") is True
    value = {"checks": checks, "audit_passed": all(checks.values()),
             "rows_audited": len(rows), "seal_failures": seal_failures[:50],
             "strict_rule_mismatches": strict_mismatch[:50], "content_store_missing": store_missing[:50],
             "primary_recount": recount, "disagreements": disagreements}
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
