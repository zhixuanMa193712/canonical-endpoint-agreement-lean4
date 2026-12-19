"""Prespecified analysis of Exp73 (the plan is frozen in the design as ANALYSIS_PLAN).

For every frozen pair whose two members have complete rows, every next tactic of the pair's
groups is compared under each comparison that counts the pair as a duplicate pair. A failure is
a tactic that succeeds on one state only, or succeeds on both with results that the comparison
distinguishes. A failure in which the tactic succeeds on one state only and leaves that state
equal to where it started, under the comparison, is an idle step (Definition 2); idle steps are
counted separately.

Primary (formal stage): a state with at least one compared strict pair fails when one of its
strict pairs has a failure under the strict comparison that is not an idle step. With at least
300 such states, the strict comparison passes when the one-sided 95% upper Wilson bound of the
share of failing states is at most 1%.

The pilot is analysed for its gate. `--followups` analyses the two-step check and the Exp69
follow-up after followup_exp73.py has run them.
"""
from __future__ import annotations

import argparse
import json
import math
import random
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean
from typing import Any

from experiment73_protocol import (
    ARTIFACT_ROOT, BOOTSTRAP_REPLICATES, BOOTSTRAP_SEED, CLASSES, COMPARISONS, CONFIRM_PER_CELL, CONFIRM_SEED,
    FAIL_SHARE_MAX, GROUPS, INFORMATION_MIN_STATES, PILOT_STARTS, PROTOCOL_VERSION, STAGES, TESTED, VERSION,
    assert_sealed,
    atomic_json_dump, atomic_jsonl_dump, file_sha256, json_sha256, load_text, read_json, read_jsonl,
    sealed_receipt, seal, tactic_head, wilson, wilson_upper_one_sided,
)
from experiment73_runner import job_paths
from run_exp73 import load_design

KINDS = ("success_differs", "result_differs", "idle")


def load_stage(root: Path, stage: str, check_locks: bool = True) -> dict[str, Any]:
    design = load_design(root, stage, check_locks)
    plans = {p["member_id"]: p for p in read_jsonl(root / "frozen" / stage / "members.jsonl")}
    pairs = read_jsonl(root / "frozen" / stage / "pairs.jsonl")
    jobs = read_jsonl(root / "frozen" / stage / "jobs.jsonl")
    members = {m["member_id"]: m for m in read_jsonl(root / "frame" / stage / "members.jsonl")}
    roots = {r["root_id"]: r for r in read_jsonl(root / "frame" / stage / "roots.jsonl")}
    outcomes: dict[str, dict[str, Any]] = defaultdict(dict)
    accounting = Counter()
    for job in jobs:
        p = job_paths(root / "execution" / stage, job["job_id"])
        if not p["rows"].is_file():
            accounting["jobs_without_row"] += 1
            continue
        row = read_json(p["rows"])
        assert_sealed(row, f"Exp73 row {job['job_id']}")
        requested = [{"member_id": b["member_id"], "tactic": b["tactic"], "continuations": len(b["continuations"]),
                      "continuations_sha256": json_sha256(b["continuations"])} for b in job["branches"]]
        if row.get("requested") != requested or row.get("config_sha256") != design["record_sha256"]:
            raise ValueError(f"an Exp73 row does not belong to its frozen job: {job['job_id']}")
        accounting["rows"] += 1
        accounting["complete_rows" if row.get("complete") else "incomplete_rows"] += 1
        got = {b["member_id"]: b for b in row.get("branches") or []}
        for b in job["branches"]:
            rec = got.get(b["member_id"])
            entry: dict[str, Any] = {"job_id": job["job_id"], "complete": False}
            if rec is not None:
                end = rec["branch"].get("endpoint") or {}
                same = rec["branch"]["ok"] and end.get("key_strict") == members[b["member_id"]]["key_strict"]
                steps = {s["tactic"]: s for s in rec["continuations"]}
                entry.update({"branch": rec["branch"], "branch_matches_measure": same, "steps": steps,
                              "complete": bool(rec["continued"] and same and len(steps) == len(b["continuations"]))})
            outcomes[b["member_id"]][job["order"]] = entry
    return {"design": design, "plans": plans, "pairs": pairs, "jobs": jobs, "members": members, "roots": roots,
            "outcomes": outcomes, "accounting": dict(accounting)}


def judge(sa: dict[str, Any], sb: dict[str, Any], key: str, start_a: dict[str, Any],
          start_b: dict[str, Any]) -> str | None:
    """The kind of failure of one next tactic on two states under one key, or None."""
    if sa["ok"] != sb["ok"]:
        step, start = (sa, start_a) if sa["ok"] else (sb, start_b)
        end = step.get("endpoint") or {}
        return "idle" if end.get(key) is not None and end.get(key) == start.get(key) else "success_differs"
    if sa["ok"] and (sa.get("endpoint") or {}).get(key) != (sb.get("endpoint") or {}).get(key):
        return "result_differs"
    return None


def evaluate_pair(data: dict[str, Any], pair: dict[str, Any]) -> dict[str, Any]:
    oa = data["outcomes"].get(pair["a"], {}).get("forward", {})
    ob = data["outcomes"].get(pair["b"], {}).get("forward", {})
    result: dict[str, Any] = {k: pair[k] for k in ("pair_id", "root_id", "class", "sources", "slug", "arm", "a", "b",
                                                     "text69_equal", "named_equal")}
    result.update({"complete": bool(oa.get("complete") and ob.get("complete")), "comparisons": {}})
    if not result["complete"]:
        return result
    ma, mb = data["members"][pair["a"]], data["members"][pair["b"]]
    comparisons = list(TESTED[pair["class"]]) + (["named"] if pair.get("named_equal") else [])
    for comp in comparisons:
        key = COMPARISONS[comp]
        per: dict[str, Any] = {}
        for g in GROUPS:
            found = []
            for t in pair["tactics"][g]:
                kind = judge(oa["steps"][t], ob["steps"][t], key, ma, mb)
                if kind:
                    found.append({"tactic": t, "kind": kind})
            per[g] = {"compared": len(pair["tactics"][g]), "failures": found}
        per["any"] = {"compared": sum(per[g]["compared"] for g in GROUPS),
                      "failures": [f for g in GROUPS for f in per[g]["failures"]]}
        result["comparisons"][comp] = per
    return result


def fails(cell: dict[str, Any], with_idle: bool = False) -> bool:
    return any(with_idle or f["kind"] != "idle" for f in cell["failures"])


def primary(evaluated: list[dict[str, Any]]) -> dict[str, Any]:
    states: dict[str, dict[str, Any]] = {}
    incomplete = 0
    for e in evaluated:
        if e["class"] != "strict":
            continue
        if not e["complete"]:
            incomplete += 1
            continue
        cell = e["comparisons"]["strict"]["any"]
        if cell["compared"] == 0:
            continue
        st = states.setdefault(e["root_id"], {"slug": e["slug"], "arm": e["arm"], "pairs": 0, "failing": False,
                                              "failing_with_idle": False})
        st["pairs"] += 1
        st["failing"] |= fails(cell)
        st["failing_with_idle"] |= fails(cell, True)
    n = len(states)
    k = sum(s["failing"] for s in states.values())
    upper = wilson_upper_one_sided(k, n)
    enough = n >= INFORMATION_MIN_STATES
    decision = "insufficient_information" if not enough else ("pass" if upper is not None and upper <= FAIL_SHARE_MAX
                                                                else "fail")
    k_idle = sum(s["failing_with_idle"] for s in states.values())
    return {"states": n, "failing_states": k, "share": k / n if n else None, "upper_one_sided_95": upper,
            "information_min_states": INFORMATION_MIN_STATES, "fail_share_max": FAIL_SHARE_MAX,
            "information_sufficient": enough, "decision": decision,
            "failing_states_with_idle": k_idle, "upper_with_idle": wilson_upper_one_sided(k_idle, n),
            "failing_repositories": len({s["slug"] for s in states.values() if s["failing"]}),
            "repositories": len({s["slug"] for s in states.values()}),
            "by_arm": {a: [sum(s["failing"] for s in states.values() if s["arm"] == a),
                           sum(s["arm"] == a for s in states.values())]
                       for a in sorted({s["arm"] for s in states.values()})},
            "strict_pairs_compared": sum(s["pairs"] for s in states.values()), "strict_pairs_incomplete": incomplete,
            "failing_state_ids": sorted(r for r, s in states.items() if s["failing"])}


def weighted_share(cells: dict[str, dict[str, list[float]]]) -> float | None:
    """Repositories equally, states equally within a repository, pairs equally within a state."""
    repos = [mean(mean(v) for v in states.values()) for states in cells.values() if states]
    return mean(repos) if repos else None


def pair_level(evaluated: list[dict[str, Any]], seed: int, replicates: int) -> dict[str, Any]:
    out = {}
    for label, with_idle in (("without_idle", False), ("with_idle", True)):
        cells: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
        for e in evaluated:
            if e["class"] == "strict" and e["complete"] and e["comparisons"]["strict"]["any"]["compared"]:
                cells[e["slug"]][e["root_id"]].append(float(fails(e["comparisons"]["strict"]["any"], with_idle)))
        rng = random.Random(seed)
        slugs = sorted(cells)
        draws = []
        for _ in range(replicates if slugs else 0):
            sample = {}
            for i, slug in enumerate(rng.choice(slugs) for _ in slugs):
                states = sorted(cells[slug])
                picked = [rng.choice(states) for _ in states]
                sample[f"{i}"] = {f"{j}": cells[slug][s] for j, s in enumerate(picked)}
            draws.append(weighted_share(sample))
        draws = sorted(d for d in draws if d is not None and not math.isnan(d))
        out[label] = {"estimate": weighted_share(cells),
                      "interval_95": [draws[int(0.025 * len(draws))], draws[min(len(draws) - 1, int(0.975 * len(draws)))]]
                      if draws else None,
                      "pairs": sum(len(v) for s in cells.values() for v in s.values()),
                      "failing_pairs": int(sum(sum(v) for s in cells.values() for v in s.values()))}
    return out


def cell_rows(evaluated: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for cls in CLASSES:
        for comp in list(TESTED[cls]) + ["named"]:
            for g in GROUPS + ("any",):
                rows = [e for e in evaluated if e["class"] == cls and e["complete"] and comp in e["comparisons"]
                        and e["comparisons"][comp][g]["compared"] > 0]
                if not rows:
                    continue
                bad = [e for e in rows if fails(e["comparisons"][comp][g])]
                bad_idle = [e for e in rows if fails(e["comparisons"][comp][g], True)]
                kinds = Counter(f["kind"] for e in rows for f in e["comparisons"][comp][g]["failures"])
                out.append({
                    "class": cls, "comparison": comp, "group": g, "compared_pairs": len(rows),
                    "failing_pairs": len(bad), "share": len(bad) / len(rows), "wilson_95": wilson(len(bad), len(rows)),
                    "failing_pairs_with_idle": len(bad_idle), "failure_kinds": dict(kinds),
                    "states_compared": len({e["root_id"] for e in rows}), "states_failing": len({e["root_id"] for e in bad}),
                    "by_sources": {s: [sum(1 for e in bad if e["sources"] == s), sum(1 for e in rows if e["sources"] == s)]
                                   for s in sorted({e["sources"] for e in rows})},
                    "by_arm": {a: [sum(1 for e in bad if e["arm"] == a), sum(1 for e in rows if e["arm"] == a)]
                               for a in sorted({e["arm"] for e in rows})},
                })
    return out


def failure_instances(evaluated: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for e in evaluated:
        for comp, per in e.get("comparisons", {}).items():
            for g in GROUPS:
                for f in per[g]["failures"]:
                    out.append({"pair_id": e["pair_id"], "root_id": e["root_id"], "class": e["class"],
                                "comparison": comp, "group": g, "tactic": f["tactic"], "kind": f["kind"],
                                "a": e["a"], "b": e["b"]})
    return out


def state_length(root: Path, data: dict[str, Any], member_id: str) -> int:
    return len(load_text(root, "state_raw", data["members"][member_id]["raw_state_sha256"]))


def select_for_confirmation(root: Path, data: dict[str, Any], instances: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Up to CONFIRM_PER_CELL non-idle failures per comparison, class and group, and the shortest per kind."""
    instances = [i for i in instances if i["kind"] != "idle"]
    chosen: dict[tuple[str, str, str], dict[str, Any]] = {}
    cells = defaultdict(list)
    for i in instances:
        cells[(i["comparison"], i["class"], i["group"])].append(i)
    for items in cells.values():
        items = sorted(items, key=lambda i: json_sha256([CONFIRM_SEED, i["pair_id"], i["comparison"], i["tactic"]]))
        for i in items[:CONFIRM_PER_CELL]:
            chosen.setdefault((i["pair_id"], i["comparison"], i["tactic"]), dict(i, reason="sample"))
    lengths: dict[str, int] = {}

    def size(i: dict[str, Any]) -> tuple:
        for m in (i["a"], i["b"]):
            if m not in lengths:
                lengths[m] = state_length(root, data, m)
        return (lengths[i["a"]] + lengths[i["b"]] + len(i["tactic"]), i["pair_id"], i["tactic"])

    shortest = defaultdict(list)
    for i in instances:
        shortest[(i["comparison"], i["kind"], i["group"])].append(i)
    for items in shortest.values():
        best = min(items, key=size)
        current = chosen.get((best["pair_id"], best["comparison"], best["tactic"]))
        chosen[(best["pair_id"], best["comparison"], best["tactic"])] = dict(
            best, reason="shortest" if current is None else "both")
    return sorted(chosen.values(), key=lambda i: (i["root_id"], i["pair_id"], i["comparison"], i["tactic"]))


def step_outcome(step: dict[str, Any]) -> tuple:
    end = step.get("endpoint") or {}
    keys = ("goal_count", "key_text", "key_struct", "key_named")
    return (step["ok"], *(end.get(k) if step["ok"] else None for k in keys))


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
    assert_sealed(summary, f"Exp73 {stage} confirmation summary")
    if summary.get("complete") is not True or summary["selection_sha256"] != file_sha256(base / "selection.jsonl"):
        raise ValueError(f"the Exp73 {stage} confirmation is incomplete or changed")
    selection = read_jsonl(base / "selection.jsonl")
    isolated: dict[tuple[str, str], dict[str, Any]] = {}
    for job in read_jsonl(base / "jobs.jsonl"):
        p = job_paths(base, job["job_id"])
        if not p["rows"].is_file():
            continue
        row = read_json(p["rows"])
        assert_sealed(row, f"Exp73 confirmation row {job['job_id']}")
        for b in row.get("branches") or []:
            if b["continued"] and len(b["continuations"]) == 1:
                isolated[(b["member_id"], b["continuations"][0]["tactic"])] = b["continuations"][0]
    rows = []
    for i in selection:
        main_a = data["outcomes"][i["a"]]["forward"]["steps"][i["tactic"]]
        main_b = data["outcomes"][i["b"]]["forward"]["steps"][i["tactic"]]
        iso_a, iso_b = isolated.get((i["a"], i["tactic"])), isolated.get((i["b"], i["tactic"]))
        ok = bool(iso_a and iso_b and step_outcome(iso_a) == step_outcome(main_a)
                  and step_outcome(iso_b) == step_outcome(main_b))
        rows.append(dict(i, confirmed=ok, isolated_present=bool(iso_a and iso_b)))
    atomic_jsonl_dump(rows, root / "analysis" / stage / "confirmation.jsonl")
    by_cell = defaultdict(lambda: [0, 0])
    for x in rows:
        by_cell[f"{x['comparison']}|{x['class']}|{x['group']}"][0] += x["confirmed"]
        by_cell[f"{x['comparison']}|{x['class']}|{x['group']}"][1] += 1
    return {"selected": len(rows), "confirmed": sum(x["confirmed"] for x in rows),
            "isolated_missing": sum(not x["isolated_present"] for x in rows), "by_cell": dict(by_cell),
            "strict_failures_confirmed": sum(x["confirmed"] for x in rows if x["comparison"] == "strict"
                                             and x["class"] == "strict"),
            "strict_failures_selected": sum(1 for x in rows if x["comparison"] == "strict" and x["class"] == "strict"),
            "rows": rows}


def example(root: Path, data: dict[str, Any], i: dict[str, Any]) -> dict[str, Any]:
    def side(member_id: str) -> dict[str, Any]:
        o = data["outcomes"][member_id]["forward"]
        step = o["steps"][i["tactic"]]
        end = step.get("endpoint") or {}
        return {"member_tactic": data["plans"][member_id]["tactic"],
                "state": load_text(root, "state_raw", data["members"][member_id]["raw_state_sha256"]),
                "next_ok": step["ok"],
                "result": load_text(root, "state_raw", end["raw_state_sha256"]) if step["ok"] else None,
                "first_error": load_text(root, "message", step["first_error"]["sha256"]) if step.get("first_error") else None,
                "error": load_text(root, "diagnostic", step["error"]["sha256"])[:600] if step.get("error") else None}
    r = data["roots"][i["root_id"]]
    return {**{k: i[k] for k in ("comparison", "kind", "group", "class", "pair_id", "tactic")},
            "theorem": r.get("decl_name"), "slug": r.get("slug"), "a": side(i["a"]), "b": side(i["b"])}


def expected_formal_states(root: Path, pilot_rate: float | None) -> dict[str, Any] | None:
    """The formal roots the qualification can supply, and the states with strict pairs the pilot rate predicts."""
    path = root / "qualification/summary.json"
    if pilot_rate is None or not path.is_file():
        return None
    q = read_json(path)
    pool = read_json(root / "pool/receipt.json")
    pilot = set(pool["pilot_repositories"])
    starts = sum(max(0, v["starts_qualified_used"] - (PILOT_STARTS if s in pilot else 0))
                 for s, v in q["repositories"].items())
    middles_rate = (q["middles_qualified"] / q["starts_qualified"]) if q["starts_qualified"] else 0.0
    roots = starts * (1 + middles_rate)
    return {"starts_per_repository": q["starts_per_repository"], "formal_starts": starts,
            "formal_roots_estimate": round(roots, 1), "states_with_strict_pairs_estimate": round(roots * pilot_rate, 1),
            "information_min_states": INFORMATION_MIN_STATES}


def analyze(root: Path, stage: str) -> dict[str, Any]:
    data = load_stage(root, stage)
    run = sealed_receipt(root / "execution" / stage / "summary.json", f"Exp73 {stage} run summary")
    if run.get("execution_complete") is not True:
        raise ValueError(f"the Exp73 {stage} run is not complete")
    evaluated = [evaluate_pair(data, p) for p in data["pairs"]]
    out = root / "analysis" / stage
    atomic_jsonl_dump(evaluated, out / "pairs.jsonl")
    instances = failure_instances(evaluated)
    atomic_jsonl_dump(instances, out / "failures.jsonl")
    mismatch = sum(1 for o in data["outcomes"].values() for x in o.values()
                   if x.get("branch") is not None and not x.get("branch_matches_measure"))
    pairs_receipt = read_json(root / "frame" / stage / "pairs_receipt.json")
    roots_evaluable = pairs_receipt["roots_evaluable"]
    rate = pairs_receipt["roots_with_strict_pairs"] / roots_evaluable if roots_evaluable else None
    value: dict[str, Any] = {
        "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage,
        "design_record_sha256": data["design"]["record_sha256"],
        "run_summary_sha256": file_sha256(root / "execution" / stage / "summary.json"),
        "accounting": data["accounting"], "members": len(data["plans"]),
        "branches_differing_from_measure": mismatch,
        "roots": pairs_receipt["roots"], "roots_evaluable": roots_evaluable,
        "roots_with_strict_pairs": pairs_receipt["roots_with_strict_pairs"], "pairs_all": pairs_receipt["pairs_all"],
        "pairs": len(evaluated), "pairs_complete": sum(e["complete"] for e in evaluated),
        "pairs_incomplete": [e["pair_id"] for e in evaluated if not e["complete"]][:200],
        "pairs_by_class": dict(Counter(e["class"] for e in evaluated if e["complete"])),
        "primary": primary(evaluated), "cells": cell_rows(evaluated),
        "failure_heads": {c: Counter(tactic_head(i["tactic"]) for i in instances
                                     if i["comparison"] == c and i["kind"] != "idle").most_common(20)
                          for c in COMPARISONS},
        "files": {name: file_sha256(out / name) for name in ("pairs.jsonl", "failures.jsonl")},
    }
    if stage == "pilot":
        check = order_check(data)
        value["order_check"] = check
        value["expected_formal"] = expected_formal_states(root, rate)
        cases = data["design"].get("lean_cases") or {}
        value["pilot_go"] = bool(run["remaining"] == 0 and data["accounting"].get("incomplete_rows", 0) == 0
                                 and data["accounting"].get("jobs_without_row", 0) == 0 and check["differences"] == 0
                                 and check["compared_steps"] > 0 and mismatch == 0 and cases.get("matched") is True
                                 and value["pairs_complete"] > 0)
        value["next_step"] = ("Fix the formal roots (freeze_exp73_roots.py --stage formal), choosing --starts from "
                              "expected_formal." if value["pilot_go"] else "STOP; the pilot did not pass its gate.")
    else:
        conf = confirmation_summary(root, stage, data)
        if conf is None:
            raise ValueError("run confirm_exp73.py --stage formal before the formal analysis")
        rows = conf.pop("rows")
        value["confirmation"] = conf
        value["pair_level"] = pair_level(evaluated, BOOTSTRAP_SEED, BOOTSTRAP_REPLICATES)
        examples = {}
        for x in rows:
            if x["confirmed"] and x["reason"] in ("shortest", "both"):
                examples.setdefault(f"{x['comparison']}|{x['kind']}|{x['group']}", example(root, data, x))
        value["examples"] = examples
        value["files"]["confirmation.jsonl"] = file_sha256(out / "confirmation.jsonl")
        value["next_step"] = "Run the follow-ups, then the independent audit and the export."
    value = seal(value)
    atomic_json_dump(value, out / "summary.json")
    return value


def brief(value: dict[str, Any]) -> dict[str, Any]:
    out = {k: value.get(k) for k in ("stage", "members", "branches_differing_from_measure", "roots", "roots_evaluable",
                                     "roots_with_strict_pairs", "pairs", "pairs_complete", "pairs_by_class",
                                     "pilot_go", "order_check", "expected_formal", "next_step", "accounting")}
    p = dict(value["primary"])
    p.pop("failing_state_ids", None)
    out["primary"] = p
    out["cells"] = [f"{c['class']:11s} {c['comparison']:6s} {c['group']:8s} {c['failing_pairs']:>5}/{c['compared_pairs']:<5}"
                    f" idle+{c['failing_pairs_with_idle'] - c['failing_pairs']:<4} {c['share']:.4f}"
                    for c in value["cells"] if c["group"] == "any"]
    if "confirmation" in value:
        out["confirmation"] = {k: value["confirmation"][k] for k in ("selected", "confirmed", "isolated_missing",
                                                                     "strict_failures_selected",
                                                                     "strict_failures_confirmed")}
        out["pair_level"] = value["pair_level"]
    return out


# ---------------------------------------------------------------------------
# Follow-ups


def analyze_followups(root: Path) -> dict[str, Any]:
    from followup_exp73 import STUDIES, item_outcomes
    value: dict[str, Any] = {"version": VERSION, "protocol_version": PROTOCOL_VERSION, "studies": {}}
    for study in STUDIES:
        summary_path = root / "followup" / study / "summary.json"
        if not summary_path.is_file():
            value["studies"][study] = None
            continue
        summary = sealed_receipt(summary_path, f"Exp73 {study} summary")
        if summary.get("complete") is not True:
            raise ValueError(f"the Exp73 follow-up {study} is not complete")
        items = item_outcomes(root, study)
        rows = []
        for it in items:
            entry = {k: it[k] for k in ("item_id", "status", "origin")}
            if it["status"] == "run":
                for comp in it["comparisons"]:
                    key = COMPARISONS[comp]
                    found = []
                    for t in it["tactics"]:
                        kind = judge(it["steps"]["a"][t], it["steps"]["b"][t], key, it["start"]["a"], it["start"]["b"])
                        if kind:
                            found.append({"tactic": t, "kind": kind})
                    entry[comp] = {"compared": len(it["tactics"]), "failures": found}
            rows.append(entry)
        atomic_jsonl_dump(rows, root / "analysis/followups" / f"{study}.jsonl")
        run_rows = [r for r in rows if r["status"] == "run"]
        cells = {}
        for comp in sorted({c for r in run_rows for c in COMPARISONS if c in r}):
            mine = [r for r in run_rows if comp in r and r[comp]["compared"]]
            bad = [r for r in mine if fails(r[comp])]
            bad_idle = [r for r in mine if fails(r[comp], True)]
            by_origin = defaultdict(lambda: [0, 0])
            for r in mine:
                label = (r["origin"] or {}).get("kind", "all")
                by_origin[label][1] += 1
                by_origin[label][0] += r in bad
            cells[comp] = {"items": len(mine), "failing": len(bad), "wilson_95": wilson(len(bad), len(mine)),
                           "failing_with_idle": len(bad_idle), "by_origin": dict(by_origin),
                           "heads": Counter(tactic_head(f["tactic"]) for r in bad for f in r[comp]["failures"]
                                            if f["kind"] != "idle").most_common(10)}
        value["studies"][study] = {"items": len(rows), "status": dict(Counter(r["status"] for r in rows)),
                                   "cells": cells,
                                   "file_sha256": file_sha256(root / "analysis/followups" / f"{study}.jsonl")}
    push1 = {r["item_id"]: r for r in read_jsonl(root / "analysis/followups/push1.jsonl")} \
        if (root / "analysis/followups/push1.jsonl").is_file() else {}
    push2 = read_jsonl(root / "analysis/followups/push2.jsonl") if (root / "analysis/followups/push2.jsonl").is_file() else []
    if push1:
        later = defaultdict(bool)
        for r in push2:
            if r["status"] == "run" and "text" in r and fails(r["text"]):
                later[r["origin"]["parent"]] = True
        diverged = {i: (r["status"] == "run" and "text" in r and fails(r["text"])) or later[i] for i, r in push1.items()}
        run_items = [i for i, r in push1.items() if r["status"] == "run"]
        value["push_diverged_within_two_steps"] = {
            "items": len(run_items), "diverged": sum(diverged[i] for i in run_items),
            "by_origin": {k: [sum(diverged[i] for i in run_items if push1[i]["origin"]["kind"] == k),
                              sum(push1[i]["origin"]["kind"] == k for i in run_items)]
                          for k in sorted({push1[i]["origin"]["kind"] for i in run_items})}}
    value = seal(value)
    atomic_json_dump(value, root / "analysis/followups/summary.json")
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--stage", choices=STAGES)
    parser.add_argument("--followups", action="store_true")
    parser.add_argument("--full", action="store_true")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    base = Path(args.artifact_root).resolve()
    if args.followups:
        print(json.dumps(analyze_followups(base), indent=2, ensure_ascii=False))
    else:
        if args.stage is None:
            raise SystemExit("--stage or --followups is required")
        result = analyze(base, args.stage)
        print(json.dumps(result if args.full else brief(result), indent=2, ensure_ascii=False))
