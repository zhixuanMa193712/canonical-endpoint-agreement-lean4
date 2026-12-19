"""Independent audit of Exp66. Imports nothing from the pipeline.

The audit checks the seals and the code locks, derives the selection again
from the frozen pool and the qualification rows, checks that qualification
executed no candidate and that every panel is the library rule, re-derives the
strict outcome of every branch, checks the content store, recounts the primary
cells of both arms with its own witness code, recomputes the primary
differences, and compares everything with analysis/summary.json.

For correction fix1 it also checks that the protocol names the first root's
protocol and measurement program version 2, that the start arm is the Exp65
fix1 export of the same Exp65 frame, and that the comparison with the first
root found only the differences the correction allows.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import zipfile
from collections import defaultdict
from pathlib import Path

EXP65_WORKER = "0412ad1a87c8cf5a3ef5fd7936e866fab3a82b089e1ecdb7b0baf65592e67c76"  # version 2
WORKER_V1 = "1cc8753ce189149f22f4acfe1d491809020c9cbf481197f199b0af581173d80b"
FIRST_ROOT_PROTOCOL = "7f9068d137465f7143611db8de23373995441c2086a9d14b87d710affae820f2"
EXP65_FIRST_PROTOCOL = "e0996d705515728ddd58d300f8c40861d1219bdf285f1e7198ee14b94076537a"
EXP65_FRAME_ROOTS = "96a752142a97c7c59d2d8fbf9243457677dba3ef15ed7bda492ad1775a47dafe"
# The start arm: the Exp65 fix1 export; its archive hash is the one frozen in the protocol.
EXP65_ZIP = ("experiment65_strict_reexecution_fix1_results.zip", None, "artifacts/v65/strict_reexecution_fix1/")
LIBRARY = ["rfl", "assumption", "trivial", "contradiction", "simp", "simpa", "simp_all", "aesop", "aesop?",
           "norm_num", "omega", "linarith", "nlinarith", "ring", "ring_nf", "positivity", "decide",
           "native_decide", "constructor", "ext", "fun_prop", "solve_by_elim", "exact?", "apply_assumption",
           "tauto", "left", "right", "intro", "intros", "all_goals simp", "all_goals aesop",
           "first | rfl | assumption"]
QUOTA = {"case_series": {"step_2": 8, "steps_3_5": 8, "steps_6_plus": 8},
         "strict_frame": {"step_2": 3, "steps_3_5": 3, "steps_6_plus": 2}}
FILL = ["steps_6_plus", "steps_3_5", "step_2"]
GROUPS = {"simp": "s", "simpa": "s", "simp_all": "s", "aesop": "a", "aesop?": "a", "ring": "r", "ring_nf": "r"}
SUGGESTIONS = {"exact?", "aesop?"}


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


def slug_dir(slug: str) -> str:
    return slug.replace("/", "__")


def head_of(tactic: str) -> str:
    text = tactic.strip()
    if not text:
        return "<empty>"
    return re.split(r"[\s\[({|;]+", text, maxsplit=1)[0] or "<empty>"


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
    buckets, goals = defaultdict(set), {}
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


def rederive_selection(pool, qualified, frames):
    """The frozen selection rule, written independently. Returns (roots, spares, missing replays)."""
    by_repo = defaultdict(list)
    for e in pool:
        by_repo[e["slug"]].append(e)
    roots, spares, missing = [], {}, []
    for slug in sorted(by_repo, key=lambda s: (["case_series", "strict_frame"].index(frames[s]), s)):
        entries = by_repo[slug]
        used, chosen = set(), {}
        for stratum in FILL:
            order = sorted((e for e in entries if e["stratum"] == stratum), key=lambda e: e["selection_key"])
            picked = []
            for e in order:
                if len(picked) == QUOTA[frames[slug]][stratum]:
                    break
                if e["theorem_key"] in used:
                    continue
                if e["rid"] not in qualified:
                    missing.append(e["rid"])
                    continue
                if qualified[e["rid"]]:
                    picked.append(e)
                    used.add(e["theorem_key"])
            chosen[stratum] = picked
        for stratum in ["step_2", "steps_3_5", "steps_6_plus"]:
            roots += [e["rid"] for e in sorted(chosen[stratum], key=lambda e: e["selection_key"])]
        taken = {e["rid"] for s in chosen.values() for e in s}
        spare = None
        for e in sorted((e for e in entries if e["rid"] not in taken), key=lambda e: e["selection_key"]):
            if e["theorem_key"] in used or e["rid"] not in qualified:
                continue
            if qualified[e["rid"]]:
                spare = e["rid"]
                break
        spares[slug] = spare
    return roots, spares, missing


def audit(root: Path, exp65_zip: Path) -> dict:
    checks = {}
    protocol = load(root / "frozen/protocol.json")
    checks["protocol_seal"] = sealed(protocol)
    package = Path(__file__).resolve().parent
    checks["code_locks"] = all((package / e["path"]).is_file() and sha_file(package / e["path"]) == e["sha256"]
                               for e in protocol["implementation_locks"])
    checks["measurement_worker_is_exp65"] = sha_file(package / "Experiment65StrictWorker.lean") == EXP65_WORKER
    fix = protocol.get("fix") or {}
    checks["fix1_protocol"] = (fix.get("predecessor_protocol_sha256") == FIRST_ROOT_PROTOCOL
                               and fix.get("predecessor_worker_sha256") == WORKER_V1
                               and fix.get("worker_sha256") == EXP65_WORKER)
    comparison_path = root / "comparison/fix1_comparison.json"
    fix1_comparison = load(comparison_path) if comparison_path.is_file() else {}
    checks["fix1_only_expected_differences"] = (
        bool(fix1_comparison) and sealed(fix1_comparison)
        and fix1_comparison.get("fix1_protocol_sha256") == sha_file(root / "frozen/protocol.json")
        and fix1_comparison.get("only_expected_differences") is True)
    checks["frame_files"] = all(sha_file(root / "frame" / n) == s for n, s in protocol["frame_files"].items())
    pool_receipt = load(root / "pool/receipt.json")
    checks["pool_frozen"] = (sealed(pool_receipt) and sha_file(root / "pool/pool.jsonl") == pool_receipt["pool_sha256"]
                             and sha_file(root / "pool/receipt.json") == protocol["pool_receipt_sha256"])
    pool = [json.loads(line) for line in (root / "pool/pool.jsonl").read_text(encoding="utf-8").splitlines() if line]
    frames = {r["slug"]: r["frame"] for r in load(root / "frame/repositories.json")}
    qualified, zero_candidates = {}, True
    qroot = root / "qualification/rows"
    for directory, _, names in os.walk(qroot):
        for name in names:
            if name.endswith(".json") and not name.endswith((".input.json", ".request.json", ".lean-output.json")):
                row = load(Path(directory) / name)
                if not sealed(row):
                    zero_candidates = False
                qualified[row["rid"]] = row.get("worker_ok") is True
                zero_candidates &= row.get("candidate_order") == [] and not row.get("branches")
    checks["qualification_executed_no_candidate"] = zero_candidates
    roots = load(root / "frame/roots.json")
    spares = load(root / "frame/spares.json")
    expected_roots, expected_spares, missing = rederive_selection(pool, qualified, frames)
    # A spare search may stop early (it is capped); a spare that was found must be the rule's spare.
    checks["selection_rederived"] = (not missing and [r["rid"] for r in roots] == expected_roots
                                     and all(expected_spares.get(s["slug"]) == s["rid"] for s in spares))
    checks["one_root_per_theorem"] = len({r["theorem_key"] for r in roots}) == len(roots)
    checks["panels_follow_library"] = all(
        r["candidates"] == [x for x in LIBRARY if x != r["authored_tactic"]][:23] for r in roots + spares)
    rows, seal_failures, strict_mismatch, store_missing = [], [], [], []
    for r in roots:
        p = root / "execution/rows" / r["frame"] / slug_dir(r["slug"]) / f"{r['rid']}.json"
        if not p.is_file():
            continue
        row = load(p)
        if not sealed(row):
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
        rows.append((r, row))
    checks["row_seals"] = not seal_failures
    checks["strict_rule_rederived"] = not strict_mismatch
    checks["content_store"] = not store_missing
    start_spec = protocol.get("start_arm_results") or {}
    checks["exp65_results_hash"] = (sha_file(exp65_zip) == start_spec.get("sha256")
                                    and start_spec.get("prefix") == EXP65_ZIP[2])
    start_rows = []
    with zipfile.ZipFile(exp65_zip) as z:
        names = set(z.namelist())
        start_protocol = json.loads(z.read(EXP65_ZIP[2] + "frozen/protocol.json").decode("utf-8"))
        checks["exp65_start_arm_is_fix1"] = (
            (start_protocol.get("fix") or {}).get("predecessor_protocol_sha256") == EXP65_FIRST_PROTOCOL
            and (start_protocol.get("fix") or {}).get("worker_sha256") == EXP65_WORKER
            and sha_bytes(z.read(EXP65_ZIP[2] + "frame/roots.json")) == EXP65_FRAME_ROOTS)
        for r in json.loads(z.read(EXP65_ZIP[2] + "frame/roots.json").decode("utf-8")):
            name = EXP65_ZIP[2] + f"execution/rows/{r['frame']}/{slug_dir(r['slug'])}/{r['rid']}.json"
            if name in names:
                start_rows.append((r, json.loads(z.read(name).decode("utf-8"))))
    summary = load(root / "analysis/summary.json")
    recount, disagreements = {}, []
    for frame in ("case_series", "strict_frame"):
        cells = {(c["arm"], c["criterion"], c["view"], c["representation"], c["label"], c["metric"]): c
                 for c in summary[frame]["cells"]}
        diffs = {(d["comparison"], d["criterion"], d["view"], d["representation"], d["label"], d["metric"]): d
                 for d in summary[frame]["differences"]}
        for criterion in ("strict", "lenient"):
            for view in ("full", "dedup"):
                for rep in ("text", "struct"):
                    per = {}
                    for arm, source in (("middle", rows), ("start", start_rows)):
                        n, pos, nt = 0, 0, 0
                        repo = defaultdict(list)
                        for r, row in source:
                            if r["frame"] != frame:
                                continue
                            if arm == "start" and not (row.get("position") or {}).get("theoremStart"):
                                continue
                            ok = row.get("strict_evaluable") if criterion == "strict" else row.get("worker_ok")
                            if not ok:
                                continue
                            p, q = flags(row, criterion, view, rep)
                            n, pos, nt = n + 1, pos + p, nt + q
                            repo[r["slug"]].append(int(q))
                        key = f"{frame}|{arm}|{criterion}|{view}|{rep}"
                        recount[key] = {"roots": n, "positive": pos, "nonterminal": nt}
                        per[arm] = {s: sum(v) / len(v) for s, v in repo.items() if v}
                        for metric, count in (("positive", pos), ("nonterminal", nt)):
                            cell = cells[(arm, criterion, view, rep, "head", metric)]
                            if (cell["roots"], cell["count"]) != (n, count):
                                disagreements.append({"cell": key + "|" + metric,
                                                      "analysis": [cell["roots"], cell["count"]], "audit": [n, count]})
                    common = [s for s in per["middle"] if s in per["start"]]
                    point = (sum(per["middle"][s] - per["start"][s] for s in common) / len(common)) if common else None
                    d = diffs[("middle-start", criterion, view, rep, "head", "nonterminal")]
                    if (point is None) != (d["difference"] is None) or (
                            point is not None and abs(point - d["difference"]) > 1e-12):
                        disagreements.append({"difference": f"{frame}|{criterion}|{view}|{rep}",
                                              "analysis": d["difference"], "audit": point})
    checks["primary_counts_and_differences_match"] = not disagreements
    value = {"checks": checks, "audit_passed": all(checks.values()), "rows_audited": len(rows),
             "start_rows_read": len(start_rows), "seal_failures": seal_failures[:50],
             "strict_rule_mismatches": strict_mismatch[:50], "content_store_missing": store_missing[:50],
             "selection_missing_replays": missing[:50], "primary_recount": recount, "disagreements": disagreements}
    value["record_sha256"] = sha_bytes(canonical(value))
    out = root / "audit/audit.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"audit_passed": value["audit_passed"], "checks": checks}, indent=2))
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", required=True)
    parser.add_argument("--exp65-results", required=True)
    args = parser.parse_args()
    result = audit(Path(args.artifact_root).resolve(), Path(args.exp65_results).resolve())
    sys.exit(0 if result["audit_passed"] else 2)
