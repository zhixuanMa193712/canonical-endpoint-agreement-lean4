"""The Exp73 follow-ups: the two-step check, and two more steps after the harmless failures of Exp69.

    python3 followup_exp73.py --study twostep     # after the formal run
    python3 followup_exp73.py --study push1       # any time after the verification
    python3 followup_exp73.py --study push2       # after push1

twostep. From the formal run, strict pairs with a next tactic that succeeded on both states with
equal results under the strict comparison and left goals: one such tactic per pair (smallest
SHA-256 with seed 730075), and 300 pairs (same order). The two results are reached again by
running the member and that tactic as one composed step, and then get the 23 programs and the
name probes of their accessible hypotheses.

push1. From the Exp69 fix1 archive, pairs equal in text (classes text_only and both) whose
failures under the textual key include an idle step (a tactic succeeds on one state only and
leaves it with the same textual key) or a difference in numbering only (both succeed and the
two results are equal after the corrected normalization). One such tactic per pair and 300
pairs (seed 730077). The two states after that tactic (or before it, on the side where it
failed) get the 23 programs and the name probes.

push2. For every push1 pair, up to 4 tactics (seed 730077) that succeeded on both states at
push1 with equal corrected text and left goals; the two results get the programs and the name
probes once more.

Each study runs in three phases, all resumable: a replay of every composed step (which must
reach the recorded state; otherwise the item is excluded and counted), the fixing of the next
tactics from the replayed names, and the run. Results are analysed by
analyze_exp73.py --followups.
"""
from __future__ import annotations

import argparse
import json
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from experiment73_protocol import (
    ARCHIVES, ARTIFACT_ROOT, CONTINUATION_CHUNK, CONTINUATION_TIMEOUT, DEFAULT_JOBS, MEASURE_CHUNK, PROGRAMS,
    PROTOCOL_VERSION, PUSH_ITEMS, PUSH_LEVEL2_PER_ITEM, PUSH_SEED, ROOT_FIELDS, TWOSTEP_ITEMS, TWOSTEP_SEED, VERSION,
    assert_sealed, atomic_json_dump, compose, endpoint_keys, file_sha256, find_archive, json_sha256,
    normalize_text,
    probe_tactics, read_json, read_jsonl, sealed_receipt, seal, write_once_jsonl,
)
from experiment73_runner import job_paths, run_jobs

STUDIES = ("twostep", "push1", "push2")
SIDES = ("a", "b")


def side_id(item_id: str, side: str) -> str:
    return f"{item_id}:{side}"


def build_twostep(root: Path) -> list[dict[str, Any]]:
    from analyze_exp73 import load_stage
    sealed_receipt(root / "execution/formal/summary.json", "Exp73 formal run summary")
    data = load_stage(root, "formal")
    chosen = []
    for p in data["pairs"]:
        if p["class"] != "strict":
            continue
        oa = data["outcomes"].get(p["a"], {}).get("forward", {})
        ob = data["outcomes"].get(p["b"], {}).get("forward", {})
        if not (oa.get("complete") and ob.get("complete")):
            continue
        options = []
        for t in sorted({t for g in p["tactics"].values() for t in g}):
            sa, sb = oa["steps"][t], ob["steps"][t]
            ea, eb = sa.get("endpoint") or {}, sb.get("endpoint") or {}
            if sa["ok"] and sb["ok"] and ea["key_strict"] == eb["key_strict"] and ea["goal_count"] > 0:
                options.append(t)
        if not options:
            continue
        t = min(options, key=lambda x: json_sha256([TWOSTEP_SEED, p["pair_id"], x]))
        r = data["roots"][p["root_id"]]
        chosen.append({
            "item_id": json_sha256(["twostep", p["pair_id"], t])[:20], "study": "twostep", "root_id": p["root_id"],
            "root": {f: r[f] for f in ROOT_FIELDS}, "slug": r["slug"],
            "origin": {"kind": "strict_pair", "pair_id": p["pair_id"], "tactic": t, "sources": p["sources"],
                       "arm": p["arm"]},
            "comparisons": ["strict", "text", "struct"],
            "sides": {x: {"prefix": [data["plans"][p[x]]["tactic"], t],
                          "expected": {"key_strict": (o["steps"][t]["endpoint"])["key_strict"]}}
                      for x, o in (("a", oa), ("b", ob))}})
    chosen.sort(key=lambda i: json_sha256([TWOSTEP_SEED, i["origin"]["pair_id"]]))
    return chosen[:TWOSTEP_ITEMS]


def exp69_load(archive: Path) -> dict[str, Any]:
    prefix = ARCHIVES["exp69_fix1"]["prefix"]
    with zipfile.ZipFile(archive) as z:
        def jsonl(name: str) -> list[dict[str, Any]]:
            return [json.loads(x) for x in z.read(prefix + name).decode("utf-8").splitlines() if x.strip()]
        roots = {r["root_id"]: r for r in jsonl("frame/roots_formal.jsonl")}
        members = {m["member_id"]: dict(m, root_id=r["root_id"]) for r in roots.values() for m in r["members"]}
        pairs = {p["pair_id"]: p for p in jsonl("frozen/formal/pairs.jsonl")}
        violations = [v for v in jsonl("analysis/formal/violations.jsonl")
                      if v["key"] == "text" and v["class"] in ("text_only", "both")]
        wanted = {x for v in violations for x in (v["a"], v["b"])}
        steps: dict[str, dict[str, dict[str, Any]]] = {}
        names = set(z.namelist())
        for job in jsonl("frozen/formal/jobs.jsonl"):
            if job.get("order", "forward") != "forward" or not wanted & {b["member_id"] for b in job["branches"]}:
                continue
            row_name = prefix + f"execution/formal/rows/{job['job_id']}.json"
            if row_name not in names:
                continue
            row = json.loads(z.read(row_name).decode("utf-8"))
            assert_sealed(row, f"Exp69 row {job['job_id']}")
            for b in row.get("branches") or []:
                if b["member_id"] in wanted and b.get("continued"):
                    steps[b["member_id"]] = {s["tactic"]: s for s in b["continuations"]}
        raw_needed = set()
        for v in violations:
            if v["a"] in steps and v["b"] in steps:
                for x in (v["a"], v["b"]):
                    raw_needed.add(members[x]["raw_state_sha256"])
                    end = steps[x][v["tactic"]].get("endpoint")
                    if steps[x][v["tactic"]]["ok"] and end:
                        raw_needed.add(end["raw_state_sha256"])
        raw = {sha: z.read(prefix + f"content_store/state_raw/{sha[:2]}/{sha}.txt").decode("utf-8")
               for sha in raw_needed}
    return {"roots": roots, "members": members, "pairs": pairs, "violations": violations, "steps": steps, "raw": raw}


def corrected_key(raw: str, goal_count: int) -> str:
    return endpoint_keys(raw, "", None, goal_count)["key_text"]


def harmless_kind(d: dict[str, Any], v: dict[str, Any]) -> str | None:
    """'idle' or 'numbering' when the Exp69 text failure is of that kind, else None."""
    if v["a"] not in d["steps"] or v["b"] not in d["steps"]:
        return None
    sa, sb = d["steps"][v["a"]][v["tactic"]], d["steps"][v["b"]][v["tactic"]]
    if v["kind"] == "success_differs":
        step, member = (sa, d["members"][v["a"]]) if sa["ok"] else (sb, d["members"][v["b"]])
        return "idle" if (step.get("endpoint") or {}).get("key_text") == member["key_text"] else None
    ea, eb = sa["endpoint"], sb["endpoint"]
    if ea["goal_count"] == eb["goal_count"] and \
            normalize_text(d["raw"][ea["raw_state_sha256"]]) == normalize_text(d["raw"][eb["raw_state_sha256"]]):
        return "numbering"
    return None


def build_push1(root: Path, archive: str | None) -> list[dict[str, Any]]:
    mapping = read_json(root / "environment/checkout_map.json")["repositories"]
    d = exp69_load(find_archive("exp69_fix1", archive))
    options: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for v in d["violations"]:
        kind = harmless_kind(d, v)
        if kind is not None:
            options[v["pair_id"]].append((v["tactic"], kind))
    chosen = []
    for pair_id, opts in options.items():
        p = d["pairs"][pair_id]
        r = d["roots"][p["root_id"]]
        if r["slug"] not in mapping:
            continue
        t, kind = min(opts, key=lambda o: json_sha256([PUSH_SEED, pair_id, o[0]]))
        sides = {}
        for x in SIDES:
            m = d["members"][p[x]]
            s = d["steps"][p[x]][t]
            end = (s.get("endpoint") or {}) if s["ok"] else m
            # The replayed state must have the recorded structure and the recorded corrected text
            # (the numbering of internal names may differ between two runs).
            sides[x] = {"prefix": [m["tactic"], t] if s["ok"] else [m["tactic"]],
                        "expected": {"key_text": corrected_key(d["raw"][end["raw_state_sha256"]], end["goal_count"]),
                                     "key_struct": end["key_struct"]}}
        chosen.append({
            "item_id": json_sha256(["push1", pair_id, t])[:20], "study": "push1", "root_id": r["root_id"],
            "root": dict({f: r[f] for f in ROOT_FIELDS if f != "project"}, project=mapping[r["slug"]]),
            "slug": r["slug"],
            "origin": {"kind": kind, "pair_id": pair_id, "tactic": t, "class": p["class"], "sources": p["sources"],
                       "arm": r.get("arm")},
            "comparisons": ["text", "text69", "strict"], "sides": sides})
    chosen.sort(key=lambda i: json_sha256([PUSH_SEED, i["origin"]["pair_id"]]))
    return chosen[:PUSH_ITEMS]


def build_push2(root: Path) -> list[dict[str, Any]]:
    summary = sealed_receipt(root / "followup/push1/summary.json", "Exp73 push1 summary")
    if summary.get("complete") is not True:
        raise ValueError("push1 is not complete")
    chosen = []
    for it in item_outcomes(root, "push1"):
        if it["status"] != "run":
            continue
        options = []
        for t in it["tactics"]:
            sa, sb = it["steps"]["a"][t], it["steps"]["b"][t]
            ea, eb = sa.get("endpoint") or {}, sb.get("endpoint") or {}
            if sa["ok"] and sb["ok"] and ea["key_text"] == eb["key_text"] and ea["goal_count"] > 0:
                options.append(t)
        for t in sorted(options, key=lambda x: json_sha256([PUSH_SEED, it["item_id"], x]))[:PUSH_LEVEL2_PER_ITEM]:
            chosen.append({
                "item_id": json_sha256(["push2", it["item_id"], t])[:20], "study": "push2", "root_id": it["root_id"],
                "root": it["root"], "slug": it["slug"],
                "origin": dict(it["origin"], parent=it["item_id"], level2_tactic=t),
                "comparisons": it["comparisons"],
                "sides": {x: {"prefix": it["prefix"][x] + [t],
                              "expected": {"key_strict": it["steps"][x][t]["endpoint"]["key_strict"]}} for x in SIDES}})
    return chosen


def replay_jobs(study: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_root: dict[str, list[tuple[dict, str]]] = defaultdict(list)
    for it in items:
        for x in SIDES:
            by_root[it["root_id"]].append((it, x))
    jobs = []
    for root_id in sorted(by_root):
        entries = by_root[root_id]
        for k in range(0, len(entries), MEASURE_CHUNK):
            chunk = entries[k:k + MEASURE_CHUNK]
            jobs.append({"job_id": json_sha256([study, "replay", root_id, k])[:24], "root_id": root_id,
                         "order": "forward", "root": chunk[0][0]["root"],
                         "branches": [{"member_id": side_id(it["item_id"], x), "tactic": compose(it["sides"][x]["prefix"]),
                                       "continuations": []} for it, x in chunk]})
    return jobs


def branch_records(base: Path, jobs: list[dict[str, Any]], config: str) -> dict[str, dict[str, Any]]:
    out = {}
    for job in jobs:
        p = job_paths(base, job["job_id"])
        if not p["rows"].is_file():
            continue
        row = read_json(p["rows"])
        assert_sealed(row, f"Exp73 follow-up row {job['job_id']}")
        if row.get("config_sha256") != config:
            raise ValueError(f"a follow-up row belongs to another configuration: {job['job_id']}")
        for b in row.get("branches") or []:
            out[b["member_id"]] = dict(b, complete_row=bool(row.get("worker_ok")))
    return out


def check_items(items: list[dict[str, Any]], records: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for it in items:
        status, names, ends = "ready", set(), {}
        for x in SIDES:
            rec = records.get(side_id(it["item_id"], x))
            if rec is None or not rec["complete_row"]:
                status = "replay_missing"
                break
            end = rec["branch"].get("endpoint") or {}
            if not rec["branch"]["ok"]:
                status = "prefix_failed"
                break
            if end["goal_count"] == 0:
                status = "no_goals"
                break
            if any(end.get(k) != v for k, v in it["sides"][x]["expected"].items()):
                status = "prefix_mismatch"
                break
            names.update(rec["branch"].get("names") or [])
            ends[x] = end["key_strict"]
        out.append({"item_id": it["item_id"], "status": status,
                    "tactics": list(PROGRAMS) + probe_tactics(names) if status == "ready" else [],
                    "replayed_key_strict": ends if status == "ready" else {}})
    return out


def run_jobs_for(study: str, items: list[dict[str, Any]], checked: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ready = {c["item_id"]: c for c in checked if c["status"] == "ready"}
    by_root: dict[str, list[tuple[dict, str]]] = defaultdict(list)
    for it in items:
        if it["item_id"] in ready:
            for x in SIDES:
                by_root[it["root_id"]].append((it, x))
    jobs = []
    for root_id in sorted(by_root):
        entries = by_root[root_id]
        for k in range(0, len(entries), CONTINUATION_CHUNK):
            chunk = entries[k:k + CONTINUATION_CHUNK]
            jobs.append({"job_id": json_sha256([study, "run", root_id, k])[:24], "root_id": root_id,
                         "order": "forward", "root": chunk[0][0]["root"],
                         "branches": [{"member_id": side_id(it["item_id"], x), "tactic": compose(it["sides"][x]["prefix"]),
                                       "continuations": ready[it["item_id"]]["tactics"]} for it, x in chunk]})
    return jobs


def followup(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    study = args.study
    base = root / "followup" / study
    if (base / "items.jsonl").exists():
        items = read_jsonl(base / "items.jsonl")
    else:
        items = (build_twostep(root) if study == "twostep" else build_push1(root, args.exp69)
                 if study == "push1" else build_push2(root))
        write_once_jsonl(items, base / "items.jsonl", f"Exp73 {study} items")
    replay = replay_jobs(study, items)
    write_once_jsonl(replay, base / "replay_jobs.jsonl", f"Exp73 {study} replay jobs")
    replay_config = file_sha256(base / "items.jsonl")

    def replay_input(job: dict[str, Any]) -> dict[str, Any]:
        return {"job_id": job["job_id"], "stage": study, "kind": "followup_replay", "order": "forward",
                "artifact_root": str(root), "root": job["root"], "branches": job["branches"],
                "config_sha256": replay_config}

    first = run_jobs(base / "replay", replay, replay_input, args.jobs, args.timeout, root / "logs" / f"{study}.log",
                     f"EXP73-{study.upper()}-REPLAY")
    if first["remaining"]:
        raise SystemExit(2)
    checked = check_items(items, branch_records(base / "replay", replay, replay_config))
    write_once_jsonl(checked, base / "checked.jsonl", f"Exp73 {study} checked items")
    jobs = run_jobs_for(study, items, checked)
    write_once_jsonl(jobs, base / "run_jobs.jsonl", f"Exp73 {study} run jobs")
    run_config = file_sha256(base / "checked.jsonl")

    def run_input(job: dict[str, Any]) -> dict[str, Any]:
        return {"job_id": job["job_id"], "stage": study, "kind": "followup_run", "order": "forward",
                "artifact_root": str(root), "root": job["root"], "branches": job["branches"],
                "config_sha256": run_config}

    second = run_jobs(base / "run", jobs, run_input, args.jobs, args.timeout, root / "logs" / f"{study}.log",
                      f"EXP73-{study.upper()}-RUN")
    value = seal({"version": VERSION, "protocol_version": PROTOCOL_VERSION, "study": study, "items": len(items),
                  "origins": dict(Counter(i["origin"]["kind"] for i in items)),
                  "checked": dict(Counter(c["status"] for c in checked)), "replay": first, "run": second,
                  "files": {name: file_sha256(base / name) for name in ("items.jsonl", "replay_jobs.jsonl",
                                                                          "checked.jsonl", "run_jobs.jsonl")},
                  "complete": first["remaining"] == 0 and second["remaining"] == 0})
    atomic_json_dump(value, base / "summary.json")
    print(json.dumps({k: value[k] for k in ("study", "items", "origins", "checked", "complete")}, indent=2))
    return value


def item_outcomes(root: Path, study: str) -> list[dict[str, Any]]:
    """Every item with its status and, when run, the steps of both sides and the states they started from."""
    base = root / "followup" / study
    summary = sealed_receipt(base / "summary.json", f"Exp73 {study} summary")
    items = read_jsonl(base / "items.jsonl")
    checked = {c["item_id"]: c for c in read_jsonl(base / "checked.jsonl")}
    records = branch_records(base / "run", read_jsonl(base / "run_jobs.jsonl"), summary["files"]["checked.jsonl"])
    out = []
    for it in items:
        c = checked[it["item_id"]]
        value = {"item_id": it["item_id"], "root_id": it["root_id"], "root": it["root"], "slug": it["slug"],
                 "origin": it["origin"], "comparisons": it["comparisons"],
                 "prefix": {x: it["sides"][x]["prefix"] for x in SIDES}, "status": c["status"], "tactics": c["tactics"]}
        if c["status"] == "ready":
            recs = {x: records.get(side_id(it["item_id"], x)) for x in SIDES}
            if any(r is None or not r.get("continued") or len(r["continuations"]) != len(c["tactics"]) for r in recs.values()):
                value["status"] = "run_incomplete"
            elif any((recs[x]["branch"].get("endpoint") or {}).get("key_strict") != c["replayed_key_strict"][x] for x in SIDES):
                value["status"] = "branch_differs"
            else:
                value.update({"status": "run", "steps": {x: {s["tactic"]: s for s in recs[x]["continuations"]} for x in SIDES},
                              "start": {x: recs[x]["branch"]["endpoint"] for x in SIDES}})
        out.append(value)
    return out


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--study", required=True, choices=STUDIES)
    parser.add_argument("--exp69", help="path of the Exp69 fix1 results archive (push1)")
    parser.add_argument("--jobs", type=int, default=DEFAULT_JOBS)
    parser.add_argument("--timeout", type=int, default=CONTINUATION_TIMEOUT)
    return parser.parse_args()


if __name__ == "__main__":
    result = followup(parse_args())
    raise SystemExit(0 if result["complete"] else 2)
