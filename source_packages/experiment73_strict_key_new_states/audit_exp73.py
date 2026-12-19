"""Independent audit of the formal Exp73 analysis.

The audit recounts from the raw files with its own code. It does not import analyze_exp73.py,
build_exp73_pairs.py or the key and pair functions of experiment73_protocol.py.

- Keys. The corrected textual key and the strict key of every member and of every recorded next
  step are recomputed from the stored printed state with the audit's own normalizer.
- Pairs. The members of every evaluable root are rebuilt from the measurement rows, the pairs
  classified and sampled with the audit's own rule; they must equal the frozen pairs.
- Next tactics. The tactics of every pair must be the 23 programs, the samples of its anchor and
  the name probes of its group.
- Primary. The states, the failing states, the bound and the decision are recounted from the
  continuation rows and must equal the analysis.
- Completeness. Every frozen job has a sealed row or an interruption record.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import defaultdict
from itertools import combinations
from pathlib import Path
from typing import Any

from experiment73_protocol import (
    ARTIFACT_ROOT, FAIL_SHARE_MAX, INFORMATION_MIN_STATES, PAIR_SEED, PAIRS_PER_ROOT, PROGRAMS, PROTOCOL_VERSION,
    VERSION, assert_sealed, atomic_json_dump, file_sha256, load_text, read_json, read_jsonl, seal,
)

SUPERSCRIPTS = "⁰¹²³⁴⁵⁶⁷⁸⁹"
PREFIXES = ("?m.", "?u.", "_uniq.", "_fvar.", "_let_match.", "_match.", "_auxLemma.")


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def jsha(value: Any) -> str:
    return sha(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")))


def own_normalize(raw: str) -> str:
    """Renumber internal names by a left-to-right scan, one counter per kind."""
    s = raw.replace("\r\n", "\n").replace("\r", "\n").strip()
    out, i, seen, count = [], 0, {}, defaultdict(int)

    def number(kind: str, ident: str) -> str:
        if (kind, ident) not in seen:
            count[kind] += 1
            seen[(kind, ident)] = count[kind]
        return f"{kind}#{seen[(kind, ident)]}"

    while i < len(s):
        hit = None
        for p in PREFIXES:
            if s.startswith(p, i):
                j = i + len(p)
                while j < len(s) and s[j].isascii() and s[j].isdigit():
                    j += 1
                if j > i + len(p):
                    hit = (number(p, s[i + len(p):j]), j)
                break
        if hit is None and s.startswith("_proof_", i):
            j = i + len("_proof_")
            while j < len(s) and s[j].isascii() and s[j].isdigit():
                j += 1
            if j > i + len("_proof_"):
                hit = (number("_proof_", s[i + 7:j]), j)
        if hit is None and s[i] == "✝":
            j = i + 1
            while j < len(s) and s[j] in SUPERSCRIPTS:
                j += 1
            hit = (number("✝", s[i + 1:j]), j)
        if hit is None:
            out.append(s[i])
            i += 1
        else:
            out.append(hit[0])
            i = hit[1]
    lines = [" ".join(part for part in line.strip().replace("\t", " ").split(" ") if part)
             for line in "".join(out).splitlines()]
    return "\n".join(line for line in lines if line)


def own_keys(root: Path, end: dict[str, Any]) -> tuple[str, str]:
    raw = load_text(root, "state_raw", end["raw_state_sha256"])
    key_text = jsha(["text_c", sha(own_normalize(raw)), end["goal_count"]])
    return key_text, jsha(["strict", key_text, end["key_struct"]])


def job_rows(base: Path, jobs: list[dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], bool]:
    rows, complete = {}, True
    for job in jobs:
        row_path = base / "rows" / f"{job['job_id']}.json"
        if row_path.is_file():
            row = read_json(row_path)
            assert_sealed(row, f"row {job['job_id']}")
            rows[job["job_id"]] = row
        elif not (base / "interrupted" / f"{job['job_id']}.json").is_file():
            complete = False
    return rows, complete


def audit(root: Path) -> dict[str, Any]:
    design = read_json(root / "frozen/formal/design.json")
    assert_sealed(design, "Exp73 formal design")
    analysis = read_json(root / "analysis/formal/summary.json")
    assert_sealed(analysis, "Exp73 formal analysis")
    checks: dict[str, bool] = {
        "frozen_files_unchanged": all(file_sha256(root / "frozen/formal" / n) == s for n, s in design["files"].items()),
        "analysis_belongs_to_design": analysis["design_record_sha256"] == design["record_sha256"],
    }
    problems: list[str] = []
    frame_roots = {r["root_id"]: r for r in read_jsonl(root / "frame/formal/roots.jsonl")}
    members = {m["member_id"]: m for m in read_jsonl(root / "frame/formal/members.jsonl")}
    pairs = read_jsonl(root / "frozen/formal/pairs.jsonl")

    # Pairs, rebuilt from the measurement rows.
    m_jobs = read_jsonl(root / "measure/formal/jobs.jsonl")
    m_rows, m_complete = job_rows(root / "measure/formal", m_jobs)
    cands = {c["root_id"]: {x["member_id"]: x for x in c["candidates"]}
             for c in read_jsonl(root / "measure/formal/candidates.jsonl")}
    by_root = defaultdict(list)
    for job in m_jobs:
        by_root[job["root_id"]].append(job)
    own_pairs = set()
    keys_ok = True
    for root_id, jobs in by_root.items():
        r = frame_roots[root_id]
        rows = [m_rows.get(j["job_id"]) for j in jobs]
        if any(row is None or row.get("worker_ok") is not True for row in rows):
            continue
        if any((row["root"].get("initial") or {}).get("key_strict") != r["initial"]["key_strict"] or
               not row["root"]["authored"]["ok"] or
               row["root"]["authored"]["endpoint"]["key_strict"] != row["root"]["original"]["key_strict"] for row in rows):
            continue
        mine = []
        for row in rows:
            for b in row["branches"]:
                rec = b["branch"]
                end = rec.get("endpoint")
                if not rec["ok"] or not end or end["goal_count"] == 0:
                    continue
                text, strict = own_keys(root, end)
                if (text, strict) != (end["key_text"], end["key_strict"]):
                    keys_ok = False
                    problems.append(f"{b['member_id']}: keys differ from the audit's normalizer")
                initial_text, initial_strict = own_keys(root, r["initial"])
                if strict == initial_strict:
                    continue
                mine.append((cands[root_id][b["member_id"]]["index"], b["member_id"], text, end["key_struct"]))
        mine.sort()
        classes = defaultdict(list)
        for a, b in combinations(mine, 2):
            same_text, same_struct = a[2] == b[2], a[3] == b[3]
            cls = "strict" if same_text and same_struct else "text_only" if same_text else \
                "struct_only" if same_struct else None
            if cls:
                classes[cls].append((a[1], b[1]))
        for cls, items in classes.items():
            items.sort(key=lambda ab: jsha([PAIR_SEED, root_id, cls, ab[0], ab[1]]))
            for a, b in items[:PAIRS_PER_ROOT[cls]]:
                own_pairs.add((root_id, cls, a, b))
    checks["measurement_complete"] = m_complete
    checks["keys_recomputed"] = keys_ok
    frozen_pairs = {(p["root_id"], p["class"], p["a"], p["b"]) for p in pairs}
    checks["pairs_reconstructed"] = own_pairs == frozen_pairs
    if own_pairs != frozen_pairs:
        problems.append(f"pairs: {len(own_pairs - frozen_pairs)} missing from the frame, "
                        f"{len(frozen_pairs - own_pairs)} not reproduced")

    # Next tactics of every pair.
    names = defaultdict(set)
    for p in pairs:
        for x in (p["a"], p["b"]):
            names[(p["root_id"], p["class"], p["group"])].update(members[x]["names"])
    tactics_ok = True
    for p in pairs:
        anchor = json.loads((root / "generation/formal/anchors" / f"{p['anchor_id']}.json").read_text(encoding="utf-8"))
        probes = [f"{k} {n}" for n in sorted(names[(p["root_id"], p["class"], p["group"])]) for k in ("exact", "clear", "revert")]
        if p["tactics"] != {"programs": list(PROGRAMS), "model": anchor.get("tactics") or [], "names": probes}:
            tactics_ok = False
            problems.append(f"{p['pair_id']}: next tactics differ")
    checks["next_tactics_reconstructed"] = tactics_ok

    # Primary, recounted from the continuation rows.
    c_jobs = read_jsonl(root / "frozen/formal/jobs.jsonl")
    c_rows, c_complete = job_rows(root / "execution/formal", c_jobs)
    checks["continuations_complete"] = c_complete
    steps: dict[str, dict[str, Any]] = {}
    for job in c_jobs:
        row = c_rows.get(job["job_id"])
        if row is None or row.get("config_sha256") != design["record_sha256"]:
            continue
        expected = {b["member_id"]: b for b in job["branches"]}
        for b in row["branches"]:
            end = b["branch"].get("endpoint") or {}
            if not b["continued"] or end.get("key_strict") != members[b["member_id"]]["key_strict"] or \
                    len(b["continuations"]) != len(expected[b["member_id"]]["continuations"]):
                continue
            mine = {}
            for s in b["continuations"]:
                if s["ok"] and s.get("endpoint"):
                    s = dict(s, own_strict=own_keys(root, s["endpoint"])[1])
                mine[s["tactic"]] = s
            steps[b["member_id"]] = mine
    states: dict[str, list[bool]] = defaultdict(list)
    for p in pairs:
        if p["class"] != "strict" or p["a"] not in steps or p["b"] not in steps:
            continue
        failing = False
        for t in p["tactics"]["programs"] + p["tactics"]["model"] + p["tactics"]["names"]:
            sa, sb = steps[p["a"]][t], steps[p["b"]][t]
            if sa["ok"] and sb["ok"]:
                failing |= sa["own_strict"] != sb["own_strict"]
            elif sa["ok"] != sb["ok"]:
                s, m = (sa, p["a"]) if sa["ok"] else (sb, p["b"])
                failing |= s["own_strict"] != members[m]["key_strict"]
        states[p["root_id"]].append(failing)
    n = len(states)
    k = sum(any(v) for v in states.values())
    z = 1.6448536269514722
    upper = None
    if n:
        ph = k / n
        upper = min(1.0, ((ph + z * z / (2 * n)) + z * math.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n)))
                    / (1 + z * z / n))
    decision = "insufficient_information" if n < INFORMATION_MIN_STATES else \
        ("pass" if upper is not None and upper <= FAIL_SHARE_MAX else "fail")
    reported = analysis["primary"]
    checks["primary_reconstructed"] = (reported["states"] == n and reported["failing_states"] == k
                                       and reported["decision"] == decision
                                       and (upper is None) == (reported["upper_one_sided_95"] is None)
                                       and (upper is None or abs(upper - reported["upper_one_sided_95"]) < 1e-12))
    if not checks["primary_reconstructed"]:
        problems.append(f"primary: audit {n} states, {k} failing, {decision}; analysis {reported['states']}, "
                        f"{reported['failing_states']}, {reported['decision']}")
    passed = all(checks.values())
    value = seal({"version": VERSION, "protocol_version": PROTOCOL_VERSION, "checks": checks, "problems": problems[:50],
                  "recount": {"states": n, "failing_states": k, "upper_one_sided_95": upper, "decision": decision},
                  "audit_passed": passed, "analysis_sha256": file_sha256(root / "analysis/formal/summary.json"),
                  "next_step": "Export." if passed else "STOP; the audit failed."})
    atomic_json_dump(value, root / "audit/audit.json")
    print(json.dumps({k: value[k] for k in ("checks", "problems", "recount", "audit_passed", "next_step")}, indent=2))
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    audit(Path(parser.parse_args().artifact_root).resolve())
