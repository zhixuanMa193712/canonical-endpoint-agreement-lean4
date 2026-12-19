"""Prespecified analysis of Exp69 (the plan is frozen in the design as ANALYSIS_PLAN).

For every frozen pair whose two members have complete rows, every continuation that both
members executed is compared. Under a key, a continuation violates the pair when it succeeds
on one member only, or succeeds on both with results that differ under that key. The measure is
the share of compared pairs with a violation, for each key, class and continuation group, with
95% Wilson intervals. The pilot is analysed for its gate (complete jobs, the same outcomes in
the forward and the reverse run); the formal stage adds the confirmation of a sample of the
violations and the shortest confirmed instance of every key, kind and group.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from experiment69_protocol import (
    ARTIFACT_ROOT, CLASS_KEYS, CLASSES, CONFIRM_PER_CELL, CONFIRM_SEED, GROUPS, PROTOCOL_VERSION, STAGES, VERSION,
    assert_sealed, atomic_json_dump, atomic_jsonl_dump, file_sha256, json_sha256, load_text, read_json, read_jsonl,
    seal, tactic_head, validate_locks, wilson,
)
from experiment69_runner import job_paths

ALL_KEYS = ("text", "struct", "named")
KINDS = ("success_differs", "result_differs")


def load_stage(root: Path, stage: str, check_locks: bool = True) -> dict[str, Any]:
    design = read_json(root / "frozen" / stage / "design.json")
    assert_sealed(design, f"Exp69 {stage} design")
    for name, sha in design["files"].items():
        if file_sha256(root / "frozen" / stage / name) != sha:
            raise ValueError(f"Exp69 {stage} frozen file changed: {name}")
    if check_locks:
        validate_locks(design["implementation_locks"])
    plans = {p["member_id"]: p for p in read_jsonl(root / "frozen" / stage / "members.jsonl")}
    pairs = read_jsonl(root / "frozen" / stage / "pairs.jsonl")
    jobs = read_jsonl(root / "frozen" / stage / "jobs.jsonl")
    replay = {m["member_id"]: m for m in read_jsonl(root / "replay" / stage / "members.jsonl")}
    frame_roots = {r["root_id"]: r for r in read_jsonl(root / "frame" / f"roots_{stage}.jsonl")}
    frame_members = {m["member_id"]: m for r in frame_roots.values() for m in r["members"]}
    outcomes: dict[str, dict[str, Any]] = defaultdict(dict)
    accounting = Counter()
    for job in jobs:
        p = job_paths(root / "execution" / stage, job["job_id"])
        if not p["rows"].is_file():
            accounting["jobs_without_row"] += 1
            continue
        row = read_json(p["rows"])
        assert_sealed(row, f"Exp69 row {job['job_id']}")
        requested = [{"member_id": b["member_id"], "tactic": b["tactic"], "continuations": len(b["continuations"]),
                      "continuations_sha256": json_sha256(b["continuations"])} for b in job["branches"]]
        if row.get("requested") != requested or row.get("config_sha256") != design["record_sha256"]:
            raise ValueError(f"an Exp69 row does not belong to its frozen job: {job['job_id']}")
        accounting["rows"] += 1
        accounting["complete_rows" if row.get("complete") else "incomplete_rows"] += 1
        got = {b["member_id"]: b for b in row.get("branches") or []}
        for b in job["branches"]:
            rec = got.get(b["member_id"])
            entry: dict[str, Any] = {"job_id": job["job_id"], "complete": False}
            if rec is not None:
                fm = frame_members[b["member_id"]]
                end = rec["branch"].get("endpoint") or {}
                same = (rec["branch"]["ok"] and end.get("key_text") == fm["key_text"]
                        and end.get("key_struct") == fm["key_struct"])
                steps = {s["tactic"]: s for s in rec["continuations"]}
                entry.update({"branch": rec["branch"], "branch_matches_replay": same, "steps": steps,
                              "complete": bool(rec["continued"] and same and len(steps) == len(b["continuations"]))})
            outcomes[b["member_id"]][job["order"]] = entry
    return {"design": design, "plans": plans, "pairs": pairs, "jobs": jobs, "replay": replay,
            "frame_roots": frame_roots, "frame_members": frame_members, "outcomes": outcomes,
            "accounting": dict(accounting)}


def step_outcome(step: dict[str, Any]) -> tuple:
    end = step.get("endpoint") or {}
    return (step["ok"], end.get("goal_count") if step["ok"] else None,
            *(end.get(f"key_{k}") if step["ok"] else None for k in ALL_KEYS))


def compare(sa: dict[str, Any], sb: dict[str, Any], key: str) -> str | None:
    if sa["ok"] != sb["ok"]:
        return "success_differs"
    if sa["ok"] and (sa.get("endpoint") or {}).get(f"key_{key}") != (sb.get("endpoint") or {}).get(f"key_{key}"):
        return "result_differs"
    return None


def keys_of(pair: dict[str, Any]) -> list[str]:
    return list(CLASS_KEYS[pair["class"]]) + (["named"] if pair.get("named_equal") else [])


def group_tactics(la: dict[str, list[str]], lb: dict[str, list[str]], common: list[str], key: str) -> dict[str, list[str]]:
    model_label = {"text": "model:text", "struct": "model:struct"}.get(key)
    out = {"programs": [], "model": [], "names": []}
    for t in common:
        a, b = la.get(t, []), lb.get(t, [])
        if "programs" in a and "programs" in b:
            out["programs"].append(t)
        if model_label is not None:
            if model_label in a and model_label in b:
                out["model"].append(t)
        elif any(x.startswith("model:") for x in a) and any(x.startswith("model:") for x in b):
            out["model"].append(t)
        if "names" in a and "names" in b:
            out["names"].append(t)
    return out


def evaluate_pair(data: dict[str, Any], pair: dict[str, Any]) -> dict[str, Any]:
    oa = data["outcomes"].get(pair["a"], {}).get("forward", {})
    ob = data["outcomes"].get(pair["b"], {}).get("forward", {})
    r = data["frame_roots"][pair["root_id"]]
    result: dict[str, Any] = {"pair_id": pair["pair_id"], "root_id": pair["root_id"], "class": pair["class"],
                              "sources": pair["sources"], "named_equal": pair.get("named_equal", False),
                              "arm": r.get("arm"), "slug": r.get("slug"), "a": pair["a"], "b": pair["b"],
                              "complete": bool(oa.get("complete") and ob.get("complete")), "keys": {}}
    if not result["complete"]:
        return result
    pa, pb = data["plans"][pair["a"]], data["plans"][pair["b"]]
    common = [t for t in pa["continuations"] if t in ob["steps"] and t in oa["steps"]]
    for key in keys_of(pair):
        groups = group_tactics(pa["labels"], pb["labels"], common, key)
        groups["any"] = sorted(set(groups["programs"]) | set(groups["model"]) | set(groups["names"]))
        per = {}
        for g, tactics in groups.items():
            found = []
            for t in tactics:
                kind = compare(oa["steps"][t], ob["steps"][t], key)
                if kind:
                    found.append({"tactic": t, "kind": kind})
            per[g] = {"compared": len(tactics), "violations": found}
        result["keys"][key] = per
    return result


def cell_rows(evaluated: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for key in ALL_KEYS:
        classes = [c for c in CLASSES if key in CLASS_KEYS[c]] if key != "named" else list(CLASSES)
        for cls in classes + ["all"]:
            for g in GROUPS + ("any",):
                rows = [e for e in evaluated if e["complete"] and key in e["keys"] and (cls == "all" or e["class"] == cls)
                        and e["keys"][key][g]["compared"] > 0]
                if key != "named" and cls == "all":
                    continue
                violating = [e for e in rows if e["keys"][key][g]["violations"]]
                kinds = Counter(k for e in violating for k in {v["kind"] for v in e["keys"][key][g]["violations"]})
                out.append({
                    "key": key, "class": cls, "group": g, "compared_pairs": len(rows), "violating_pairs": len(violating),
                    "violation_share": len(violating) / len(rows) if rows else None,
                    "wilson_95": wilson(len(violating), len(rows)),
                    "pairs_with_success_differs": kinds["success_differs"],
                    "pairs_with_result_differs": kinds["result_differs"],
                    "roots_compared": len({e["root_id"] for e in rows}),
                    "roots_with_violation": len({e["root_id"] for e in violating}),
                    "by_sources": {s: [sum(e["keys"][key][g]["violations"] != [] for e in rows if "+".join(e["sources"]) == s),
                                       sum("+".join(e["sources"]) == s for e in rows)]
                                   for s in sorted({"+".join(e["sources"]) for e in rows})},
                    "by_arm": {a: [sum(e["keys"][key][g]["violations"] != [] for e in rows if e["arm"] == a),
                                   sum(e["arm"] == a for e in rows)] for a in sorted({str(e["arm"]) for e in rows})},
                })
    return out


def violation_instances(evaluated: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for e in evaluated:
        for key, per in e["keys"].items():
            for g in GROUPS:
                for v in per[g]["violations"]:
                    out.append({"pair_id": e["pair_id"], "root_id": e["root_id"], "class": e["class"], "key": key,
                                "group": g, "tactic": v["tactic"], "kind": v["kind"], "a": e["a"], "b": e["b"]})
    return out


def state_length(root: Path, data: dict[str, Any], member_id: str) -> int:
    sha = (data["outcomes"][member_id]["forward"]["branch"].get("endpoint") or {}).get("raw_state_sha256")
    return len(load_text(root, "state_raw", sha)) if sha else 10 ** 9


def select_for_confirmation(root: Path, data: dict[str, Any], instances: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Up to CONFIRM_PER_CELL per key, class and group (seeded order), and the shortest per key, kind, group."""
    chosen: dict[tuple[str, str, str], dict[str, Any]] = {}
    cells = defaultdict(list)
    for i in instances:
        cells[(i["key"], i["class"], i["group"])].append(i)
    for items in cells.values():
        items = sorted(items, key=lambda i: json_sha256([CONFIRM_SEED, i["pair_id"], i["key"], i["tactic"]]))
        for i in items:
            if sum(1 for c in chosen.values() if (c["key"], c["class"], c["group"]) == (i["key"], i["class"], i["group"])) \
                    >= CONFIRM_PER_CELL:
                break
            chosen.setdefault((i["pair_id"], i["key"], i["tactic"]), dict(i, reason="sample"))
    lengths: dict[str, int] = {}

    def size(i: dict[str, Any]) -> tuple:
        for m in (i["a"], i["b"]):
            if m not in lengths:
                lengths[m] = state_length(root, data, m)
        return (lengths[i["a"]] + lengths[i["b"]] + len(i["tactic"]), i["pair_id"], i["tactic"])

    shortest = defaultdict(list)
    for i in instances:
        shortest[(i["key"], i["kind"], i["group"])].append(i)
    for items in shortest.values():
        best = min(items, key=size)
        current = chosen.get((best["pair_id"], best["key"], best["tactic"]))
        chosen[(best["pair_id"], best["key"], best["tactic"])] = dict(best, reason="shortest" if current is None else "both")
    return sorted(chosen.values(), key=lambda i: (i["root_id"], i["pair_id"], i["key"], i["tactic"]))


def order_check(data: dict[str, Any]) -> dict[str, Any]:
    differences, compared = [], 0
    for mid, orders in data["outcomes"].items():
        f, r = orders.get("forward"), orders.get("reverse")
        if not f or not r or not f.get("complete") or not r.get("complete"):
            continue
        if step_outcome(f["branch"]) != step_outcome(r["branch"]):
            differences.append({"member_id": mid, "tactic": "<branch>"})
        for t, s in f["steps"].items():
            compared += 1
            if t not in r["steps"] or step_outcome(s) != step_outcome(r["steps"][t]):
                differences.append({"member_id": mid, "tactic": t})
    return {"compared_steps": compared, "differences": len(differences), "examples": differences[:20]}


def confirmation_summary(root: Path, stage: str, data: dict[str, Any]) -> dict[str, Any] | None:
    base = root / "confirm" / stage
    if not (base / "summary.json").is_file():
        return None
    summary = read_json(base / "summary.json")
    assert_sealed(summary, f"Exp69 {stage} confirmation summary")
    if summary.get("complete") is not True or summary["selection_sha256"] != file_sha256(base / "selection.jsonl"):
        raise ValueError(f"the Exp69 {stage} confirmation is incomplete or changed")
    selection = read_jsonl(base / "selection.jsonl")
    jobs = read_jsonl(base / "jobs.jsonl")
    isolated: dict[tuple[str, str], dict[str, Any]] = {}
    for job in jobs:
        p = job_paths(base, job["job_id"])
        if not p["rows"].is_file():
            continue
        row = read_json(p["rows"])
        assert_sealed(row, f"Exp69 confirmation row {job['job_id']}")
        for b in row.get("branches") or []:
            if b["continued"] and len(b["continuations"]) == 1:
                isolated[(b["member_id"], b["continuations"][0]["tactic"])] = b["continuations"][0]
    confirmed, rows = 0, []
    for i in selection:
        main_a = data["outcomes"][i["a"]]["forward"]["steps"][i["tactic"]]
        main_b = data["outcomes"][i["b"]]["forward"]["steps"][i["tactic"]]
        iso_a, iso_b = isolated.get((i["a"], i["tactic"])), isolated.get((i["b"], i["tactic"]))
        ok = bool(iso_a and iso_b and step_outcome(iso_a) == step_outcome(main_a)
                  and step_outcome(iso_b) == step_outcome(main_b))
        confirmed += ok
        rows.append(dict(i, confirmed=ok, isolated_present=bool(iso_a and iso_b)))
    atomic_jsonl_dump(rows, root / "analysis" / stage / "confirmation.jsonl")
    by_cell = defaultdict(lambda: [0, 0])
    for x in rows:
        by_cell[f"{x['key']}|{x['class']}|{x['group']}"][0] += x["confirmed"]
        by_cell[f"{x['key']}|{x['class']}|{x['group']}"][1] += 1
    return {"selected": len(rows), "confirmed": confirmed, "isolated_missing": sum(not x["isolated_present"] for x in rows),
            "by_cell": dict(by_cell), "rows": rows}


def example(root: Path, data: dict[str, Any], i: dict[str, Any]) -> dict[str, Any]:
    def side(member_id: str) -> dict[str, Any]:
        o = data["outcomes"][member_id]["forward"]
        step = o["steps"][i["tactic"]]
        end, bend = step.get("endpoint") or {}, o["branch"].get("endpoint") or {}
        return {"member_tactic": data["plans"][member_id]["tactic"],
                "state": load_text(root, "state_raw", bend["raw_state_sha256"]),
                "continuation_ok": step["ok"],
                "result": load_text(root, "state_raw", end["raw_state_sha256"]) if step["ok"] else None,
                "first_error": load_text(root, "message", step["first_error"]["sha256"]) if step.get("first_error") else None,
                "error": load_text(root, "diagnostic", step["error"]["sha256"])[:600] if step.get("error") else None}
    r = data["frame_roots"][i["root_id"]]
    return {**{k: i[k] for k in ("key", "kind", "group", "class", "pair_id", "tactic")},
            "theorem_id": r.get("theorem_id"), "slug": r.get("slug"), "a": side(i["a"]), "b": side(i["b"])}


def analyze(root: Path, stage: str) -> dict[str, Any]:
    data = load_stage(root, stage)
    run = read_json(root / "execution" / stage / "summary.json")
    assert_sealed(run, f"Exp69 {stage} run summary")
    if run.get("execution_complete") is not True:
        raise ValueError(f"the Exp69 {stage} run is not complete")
    evaluated = [evaluate_pair(data, p) for p in data["pairs"]]
    out = root / "analysis" / stage
    atomic_jsonl_dump(evaluated, out / "pairs.jsonl")
    instances = violation_instances(evaluated)
    atomic_jsonl_dump(instances, out / "violations.jsonl")
    cells = cell_rows(evaluated)
    heads = {key: Counter(tactic_head(i["tactic"]) for i in instances if i["key"] == key).most_common(20) for key in ALL_KEYS}
    members_complete = sum(o.get("forward", {}).get("complete", False) for o in data["outcomes"].values())
    mismatch = sum(1 for o in data["outcomes"].values() for x in o.values()
                   if x.get("branch") is not None and not x.get("branch_matches_replay"))
    value: dict[str, Any] = {
        "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage,
        "design_record_sha256": data["design"]["record_sha256"],
        "run_summary_sha256": file_sha256(root / "execution" / stage / "summary.json"),
        "accounting": data["accounting"], "members": len(data["plans"]), "members_complete": members_complete,
        "branches_differing_from_replay": mismatch,
        "pairs": len(evaluated), "pairs_complete": sum(e["complete"] for e in evaluated),
        "pairs_incomplete": [e["pair_id"] for e in evaluated if not e["complete"]][:200],
        "pairs_by_class": dict(Counter(e["class"] for e in evaluated if e["complete"])),
        "pairs_named_equal": sum(e["named_equal"] for e in evaluated if e["complete"]),
        "cells": cells, "violation_instances": len(instances), "violation_heads": heads,
        "files": {name: file_sha256(out / name) for name in ("pairs.jsonl", "violations.jsonl")},
    }
    if stage == "pilot":
        check = order_check(data)
        value["order_check"] = check
        value["pilot_go"] = bool(run["remaining"] == 0 and data["accounting"].get("incomplete_rows", 0) == 0
                                 and data["accounting"].get("jobs_without_row", 0) == 0 and check["differences"] == 0
                                 and check["compared_steps"] > 0 and mismatch == 0
                                 and (data["design"].get("continuation_cases") or {}).get("matched") is True
                                 and value["pairs_complete"] > 0)
        value["next_step"] = "Generate and replay the formal stage, then freeze it." if value["pilot_go"] else \
            "STOP; the pilot did not pass its gate."
    else:
        conf = confirmation_summary(root, stage, data)
        if conf is None:
            raise ValueError("run confirm_exp69.py --stage formal before the formal analysis")
        rows = conf.pop("rows")
        value["confirmation"] = conf
        examples = {}
        for key in ALL_KEYS:
            for kind in KINDS:
                for g in GROUPS:
                    picks = [x for x in rows if x["confirmed"] and (x["key"], x["kind"], x["group"]) == (key, kind, g)
                             and x["reason"] in ("shortest", "both")]
                    if picks:
                        examples[f"{key}|{kind}|{g}"] = example(root, data, picks[0])
        value["examples"] = examples
        value["files"]["confirmation.jsonl"] = file_sha256(out / "confirmation.jsonl")
        value["next_step"] = "Run the independent audit and export."
    value = seal(value)
    atomic_json_dump(value, out / "summary.json")
    return value


def brief(value: dict[str, Any]) -> dict[str, Any]:
    out = {k: value.get(k) for k in ("stage", "members", "members_complete", "branches_differing_from_replay", "pairs",
                                     "pairs_complete", "pairs_by_class", "pairs_named_equal", "violation_instances",
                                     "pilot_go", "order_check", "next_step")}
    out["accounting"] = value["accounting"]
    out["cells"] = [f"{c['key']:6s} {c['class']:11s} {c['group']:8s} {c['violating_pairs']:>6}/{c['compared_pairs']:<6} "
                    f"{(c['violation_share'] or 0):.3f} {[round(x, 3) for x in c['wilson_95']] if c['wilson_95'] else None}"
                    for c in value["cells"] if c["group"] in ("any", "programs", "model", "names")]
    if "confirmation" in value:
        out["confirmation"] = {k: value["confirmation"][k] for k in ("selected", "confirmed", "isolated_missing")}
    return out


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--stage", required=True, choices=STAGES)
    parser.add_argument("--full", action="store_true")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    result = analyze(Path(args.artifact_root).resolve(), args.stage)
    print(json.dumps(result if args.full else brief(result), indent=2, ensure_ascii=False))
