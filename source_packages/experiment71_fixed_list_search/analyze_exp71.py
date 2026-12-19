"""Analyze one Exp71 stage at the level of the theorem root.

The unit is the root; the seven policies are paired within it. A policy solves
a root when its search found a proof and the proof recompiled
(recompile_exp71.py). The decision is made for sibling_both and for global_both
against full, with the four conditions of Exp62, Exp68 and Exp70 in order:
integrity, the information gate, coverage noninferiority and tactic-call
efficiency. The same decision is also computed with search-level solves.

Prespecified and reported without a decision:
- the prediction of Theorem 1 for sibling_both and global_both at every root
  that full solves without a timeout or a restart: solved, no more calls, no
  more expanded nodes, the same proof;
- sibling_text_divergent against sibling_text, with the number of roots where
  the divergent policy kept a member other than the first;
- the other pruning policies against full, the both key against the text key
  root by root, the exposure of the text policies, the duplicates under each
  key at the nodes of full, the recompilation, the restarts, and the two sets
  separately.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import statistics
from pathlib import Path
from typing import Any

from experiment71_protocol import (
    ARTIFACT_ROOT, BOOTSTRAP_REPLICATES, BOOTSTRAP_SEED, COVERAGE_NONINFERIORITY_MARGIN, EFFICIENCY_PAIR_FRACTION,
    INFORMATION_FRACTION, KEY_COMPARISONS, KEYS, MIN_WITNESS_DEPTH, ONE_SIDED_Z, POLICIES, POLICY_KEY,
    PRIMARY_POLICIES, PROTOCOL_VERSION, PRUNING_POLICIES, STRATA, VERSION, assert_sealed, atomic_csv_dump,
    atomic_json_dump, atomic_jsonl_dump, control_unit_id, file_sha256, proof_unit_id, read_json, read_jsonl,
    repl_paths, required_count, seal, validate_implementation_locks, validate_repl, wilson_interval, wilson_upper,
)

LEVELS = ("verified", "search")
STRUCTURE_COUNTERS = ("sibling_duplicates_text", "sibling_duplicates_struct", "sibling_duplicates_both",
                      "text_groups_split_by_structure", "structure_groups_split_by_text")
TEXT_POLICIES = tuple(p for p in PRUNING_POLICIES if POLICY_KEY[p] == "text")


def percentile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    low, high = int(math.floor(position)), int(math.ceil(position))
    if low == high:
        return ordered[low]
    return ordered[low] * (high - position) + ordered[high] * (position - low)


def bootstrap_mean(rows: list[dict[str, Any]], field: str) -> list[float] | None:
    """95% interval of the mean, resampling roots within each depth stratum (as Exp62, Exp68 and Exp70)."""
    pools = {s: [float(r[field]) for r in rows if r["stratum"] == s and r[field] is not None] for s in STRATA}
    if any(not pool for pool in pools.values()):
        return None
    rng = random.Random(BOOTSTRAP_SEED)
    estimates = []
    for _ in range(BOOTSTRAP_REPLICATES):
        sample = [rng.choice(pool) for pool in pools.values() for _ in range(len(pool))]
        estimates.append(statistics.fmean(sample))
    return [percentile(estimates, 0.025), percentile(estimates, 0.975)]


def load(root: Path, stage: str) -> dict[str, Any]:
    design = read_json(root / stage / "frozen/design.json")
    assert_sealed(design, f"Exp71 {stage} design")
    validate_implementation_locks(design["implementation_locks"])
    if file_sha256(root / stage / "frozen/targets.jsonl") != design["targets_sha256"] or \
            file_sha256(root / stage / "frozen/jobs.jsonl") != design["jobs_sha256"]:
        raise ValueError("Exp71 targets or jobs changed after freezing")
    if design["repl_receipt_sha256"] != file_sha256(repl_paths()["receipt"]):
        raise ValueError("the Exp70 REPL receipt changed after freezing")
    validate_repl()
    targets = {t["target_id"]: t for t in read_jsonl(root / stage / "frozen/targets.jsonl")}
    jobs = read_jsonl(root / stage / "frozen/jobs.jsonl")
    by_root: dict[str, dict[str, dict[str, Any]]] = {}
    for job in jobs:
        path = root / stage / "execution/jobs" / f"{job['job_id']}.json"
        if not path.is_file():
            raise FileNotFoundError(f"the Exp71 {stage} search is incomplete: {path}")
        row = read_json(path)
        assert_sealed(row, f"Exp71 job {job['job_id']}")
        if row.get("job") != job:
            raise ValueError("an Exp71 receipt differs from its frozen job")
        by_root.setdefault(job["target_id"], {})[job["policy"]] = row
    if set(by_root) != set(design["root_order"]) or set(targets) != set(design["root_order"]):
        raise ValueError("Exp71 root accounting changed")
    summary = read_json(root / stage / "recompile/summary.json")
    assert_sealed(summary, f"Exp71 {stage} recompilation")
    job_units = read_json(root / stage / "recompile/job_units.json")
    assert_sealed(job_units, f"Exp71 {stage} recompilation units")
    if summary["job_units_sha256"] != file_sha256(root / stage / "recompile/job_units.json"):
        raise ValueError("the Exp71 recompilation units changed")
    units: dict[str, dict[str, Any]] = {}
    for path in sorted((root / stage / "recompile/units").glob("*.json")):
        value = read_json(path)
        assert_sealed(value, f"Exp71 recompile {path.stem}")
        units[value["unit_id"]] = value
    return {"design": design, "targets": targets, "jobs": jobs, "by_root": by_root, "summary": summary,
            "job_units": job_units["job_units"], "units": units}


def timing_confounded(row: dict[str, Any]) -> bool:
    return (row.get("stop_reason") in ("policy_timeout", "session_restart_limit")
            or int(row.get("tactic_timeouts", 0) or 0) > 0 or int(row.get("session_restarts", 0) or 0) > 0)


def policy_view(row: dict[str, Any], unit: dict[str, Any] | None) -> dict[str, Any]:
    search_solved = row.get("solved") is True
    verified = search_solved and unit is not None and unit.get("verified") is True
    length = row.get("proof_length")
    return {
        "search_solved": search_solved,
        "solved": verified,
        "search_multistep_solved": row.get("multi_step_solved") is True,
        "multistep_solved": verified and (length or 0) >= MIN_WITNESS_DEPTH,
        "proof_length": length,
        "proof": row.get("proof"),
        "tactic_invocations": int(row.get("tactic_invocations", 0)),
        "expanded_nodes": int(row.get("expanded_nodes", 0)),
        "evaluable": row.get("coverage_evaluable") is True,
        "operational_failure": row.get("operational_failure") is True,
        "stop_reason": row.get("stop_reason"),
        "policy_timeout": row.get("stop_reason") == "policy_timeout",
        "tactic_timeouts": int(row.get("tactic_timeouts", 0)),
        "session_restarts": int(row.get("session_restarts", 0)),
        "timing_confounded": timing_confounded(row),
        "divergent_choices": int(row.get("divergent_choices", 0)),
        "dropped_children": int(row.get("dropped_children", 0)),
        "dropped_children_differing_in_other_key": int(row.get("dropped_children_differing_in_other_key", 0)),
        "recompile_status": unit.get("status") if unit else None,
        "recompile_verified": unit.get("verified") if unit else None,
        "wall_clock_seconds": float(row.get("wall_clock_seconds_descriptive") or 0.0),
    }


def paired_rows(data: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for target_id in data["design"]["root_order"]:
        target, policies = data["targets"][target_id], data["by_root"][target_id]
        control = data["units"].get(control_unit_id(target_id))
        control_ok = control is not None and control.get("verified") is True
        views = {}
        for policy in POLICIES:
            row = policies[policy]
            unit = data["units"].get(data["job_units"].get(row["job_id"], ""))
            views[policy] = policy_view(row, unit)
        rec: dict[str, Any] = {"target_id": target_id, "theorem_id": target["theorem_id"], "set": target["set"],
                               "stratum": target["stratum"], "control_verified": control_ok,
                               "control_status": control.get("status") if control else None}
        for policy, view in views.items():
            rec.update({f"{policy}_{k}": v for k, v in view.items()})
        full = views["full"]
        for policy in PRUNING_POLICIES:
            view = views[policy]
            eff_complete = full["evaluable"] and view["evaluable"]
            for level in LEVELS:
                solved = "solved" if level == "verified" else "search_solved"
                complete = eff_complete and (control_ok or level == "search")
                rec[f"{policy}_{level}_coverage_complete"] = complete
                rec[f"{policy}_{level}_loss"] = (not complete) or (full[solved] and not view[solved])
                rec[f"{policy}_{level}_gain"] = complete and view[solved] and not full[solved]
            rec[f"{policy}_efficiency_complete"] = eff_complete
            rec[f"{policy}_call_saving"] = (full["tactic_invocations"] - view["tactic_invocations"]
                                            if eff_complete else None)
        out.append(rec)
    return out


def coverage(rows: list[dict[str, Any]], policy: str, level: str) -> dict[str, Any]:
    n = len(rows)
    losses = sum(r[f"{policy}_{level}_loss"] for r in rows)
    upper = wilson_upper(losses, n) if n else None
    full_key = "full_multistep_solved" if level == "verified" else "full_search_multistep_solved"
    full_multistep = sum(r[full_key] for r in rows)
    needed = required_count(n, INFORMATION_FRACTION)
    return {
        "roots": n, "complete_pairs": sum(r[f"{policy}_{level}_coverage_complete"] for r in rows),
        "incomplete_pairs_counted_as_losses": sum(not r[f"{policy}_{level}_coverage_complete"] for r in rows),
        "losses": losses, "gains": sum(r[f"{policy}_{level}_gain"] for r in rows),
        "loss_fraction": losses / n if n else None, "one_sided_95_upper": upper,
        "noninferiority_margin": COVERAGE_NONINFERIORITY_MARGIN,
        "coverage_gate": upper is not None and upper <= COVERAGE_NONINFERIORITY_MARGIN,
        "full_multistep_solves": full_multistep, "information_gate_minimum": needed,
        "information_gate": full_multistep >= needed,
        "loss_roots": [r["target_id"] for r in rows if r[f"{policy}_{level}_loss"]],
        "gain_roots": [r["target_id"] for r in rows if r[f"{policy}_{level}_gain"]],
    }


def efficiency(rows: list[dict[str, Any]], policy: str, bootstrap: bool = True) -> dict[str, Any]:
    complete = [r for r in rows if r[f"{policy}_efficiency_complete"]]
    savings = [float(r[f"{policy}_call_saving"]) for r in complete]
    mean = statistics.fmean(savings) if savings else None
    sd = statistics.stdev(savings) if len(savings) >= 2 else None
    lower = mean - ONE_SIDED_Z * sd / math.sqrt(len(savings)) if mean is not None and sd is not None else None
    needed = required_count(len(rows), EFFICIENCY_PAIR_FRACTION)
    full_calls = sum(int(r["full_tactic_invocations"]) for r in complete)
    return {
        "complete_pairs": len(complete), "minimum_complete_pairs": needed,
        "paired_mean_full_minus_policy_tactic_invocations": mean, "paired_saving_standard_deviation": sd,
        "one_sided_95_lower": lower,
        "stratified_bootstrap_95ci": bootstrap_mean(rows, f"{policy}_call_saving") if bootstrap else None,
        "total_saving_over_complete_pairs": sum(savings) if savings else None,
        "relative_saving_over_complete_pairs": (sum(savings) / full_calls if savings and full_calls else None),
        "efficiency_gate": len(complete) >= needed and lower is not None and lower > 0,
        "actual_tactic_invocations_not_planned_calls": True,
    }


def decide(policy: str, integrity_ok: bool, cov: dict[str, Any], eff: dict[str, Any]) -> str:
    if not integrity_ok:
        return "invalid"
    if not cov["information_gate"]:
        return "insufficient_multistep_solve_information"
    if not cov["coverage_gate"]:
        return f"{policy}_coverage_noninferiority_failed"
    if eff["efficiency_gate"]:
        return f"{policy}_coverage_and_tactic_call_efficiency_confirmed"
    return f"{policy}_coverage_confirmed_efficiency_not_confirmed"


def theorem1_prediction(paired: list[dict[str, Any]], policy: str) -> dict[str, Any]:
    """At every root that full solves (recompiled), without timeouts or restarts in either search."""
    eligible, confounded, exceptions = [], [], []
    for r in paired:
        if not (r["full_solved"] and r["full_evaluable"] and r[f"{policy}_evaluable"]):
            continue
        if r["full_timing_confounded"] or r[f"{policy}_timing_confounded"]:
            confounded.append(r["target_id"])
            continue
        eligible.append(r)
        checks = {
            "solved": r[f"{policy}_solved"],
            "no_more_tactic_invocations": r[f"{policy}_tactic_invocations"] <= r["full_tactic_invocations"],
            "no_more_expanded_nodes": r[f"{policy}_expanded_nodes"] <= r["full_expanded_nodes"],
            "same_proof": r[f"{policy}_proof"] == r["full_proof"],
        }
        if not all(checks.values()):
            exceptions.append({"target_id": r["target_id"], "failed": [k for k, v in checks.items() if not v],
                               "full_tactic_invocations": r["full_tactic_invocations"],
                               "policy_tactic_invocations": r[f"{policy}_tactic_invocations"],
                               "full_proof_length": r["full_proof_length"],
                               "policy_proof_length": r[f"{policy}_proof_length"]})
    return {
        "policy": policy, "roots_checked": len(eligible), "roots_with_a_timeout_or_restart": len(confounded),
        "roots_with_a_timeout_or_restart_list": confounded,
        "exceptions": exceptions, "prediction_holds": not exceptions,
        "counts": {name: sum(name in e["failed"] for e in exceptions)
                   for name in ("solved", "no_more_tactic_invocations", "no_more_expanded_nodes", "same_proof")},
    }


def key_comparison(data: dict[str, Any], paired: list[dict[str, Any]], a_policy: str, b_policy: str) -> dict[str, Any]:
    """Two policies root by root (a against b)."""
    rows = []
    for rec in paired:
        complete = rec[f"{a_policy}_evaluable"] and rec[f"{b_policy}_evaluable"]
        b_row = data["by_root"][rec["target_id"]][b_policy]
        a_row = data["by_root"][rec["target_id"]][a_policy]
        rows.append({
            "target_id": rec["target_id"], "set": rec["set"], "stratum": rec["stratum"], "complete": complete,
            "a_solved": rec[f"{a_policy}_solved"], "b_solved": rec[f"{b_policy}_solved"],
            "a_search_solved": rec[f"{a_policy}_search_solved"], "b_search_solved": rec[f"{b_policy}_search_solved"],
            "a_tactic_invocations": rec[f"{a_policy}_tactic_invocations"],
            "b_tactic_invocations": rec[f"{b_policy}_tactic_invocations"],
            "a_expanded_nodes": rec[f"{a_policy}_expanded_nodes"], "b_expanded_nodes": rec[f"{b_policy}_expanded_nodes"],
            "b_dropped_children": int(b_row.get("dropped_children", 0)),
            "b_dropped_children_with_other_structure": int(b_row.get("dropped_children_differing_in_other_key", 0)),
            "a_dropped_children": int(a_row.get("dropped_children", 0)),
            "a_divergent_choices": int(a_row.get("divergent_choices", 0)),
            "differs_in_solved": complete and rec[f"{a_policy}_solved"] != rec[f"{b_policy}_solved"],
            "differs_in_search_solved": complete and rec[f"{a_policy}_search_solved"] != rec[f"{b_policy}_search_solved"],
            "differs_in_tactic_invocations": complete and rec[f"{a_policy}_tactic_invocations"] != rec[
                f"{b_policy}_tactic_invocations"],
            "timing_confounded": rec[f"{a_policy}_timing_confounded"] or rec[f"{b_policy}_timing_confounded"],
        })
    complete = [r for r in rows if r["complete"]]
    extra = [r["a_tactic_invocations"] - r["b_tactic_invocations"] for r in complete]
    summary = {
        "a_policy": a_policy, "b_policy": b_policy, "roots": len(rows), "complete_pairs": len(complete),
        "roots_differing_in_solved": sum(r["differs_in_solved"] for r in rows),
        "a_solves_b_not": sum(r["complete"] and r["a_solved"] and not r["b_solved"] for r in rows),
        "b_solves_a_not": sum(r["complete"] and r["b_solved"] and not r["a_solved"] for r in rows),
        "roots_differing_in_search_solved": sum(r["differs_in_search_solved"] for r in rows),
        "roots_differing_in_tactic_invocations": sum(r["differs_in_tactic_invocations"] for r in rows),
        "mean_extra_tactic_invocations_of_a": statistics.fmean(extra) if extra else None,
        "total_tactic_invocations": {"a": sum(r["a_tactic_invocations"] for r in complete),
                                     "b": sum(r["b_tactic_invocations"] for r in complete)},
        "children_dropped_by_b": sum(r["b_dropped_children"] for r in rows),
        "children_dropped_by_b_with_other_structure": sum(r["b_dropped_children_with_other_structure"] for r in rows),
        "roots_where_b_dropped_a_child_with_other_structure": sum(
            r["b_dropped_children_with_other_structure"] > 0 for r in rows),
        "children_dropped_by_a": sum(r["a_dropped_children"] for r in rows),
        "roots_where_a_kept_a_member_other_than_the_first": sum(r["a_divergent_choices"] > 0 for r in rows),
        "differing_roots": [{k: r[k] for k in ("target_id", "set", "stratum", "a_solved", "b_solved",
                                               "a_tactic_invocations", "b_tactic_invocations",
                                               "b_dropped_children_with_other_structure", "a_divergent_choices",
                                               "timing_confounded")}
                            for r in rows if r["differs_in_solved"] or r["differs_in_search_solved"]
                            or r["differs_in_tactic_invocations"]],
    }
    return {"summary": summary, "rows": rows}


def exposure(data: dict[str, Any], paired: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for policy in POLICIES:
        rows = [data["by_root"][r["target_id"]][policy] for r in paired]
        ok = [row for row in rows if row.get("operational_failure") is not True]
        value = {
            "children_text_equal_to_ancestor_with_other_structure": sum(
                int(row.get("children_text_equal_to_ancestor_with_other_structure", 0)) for row in ok),
            "roots_with_such_a_child": sum(
                int(row.get("children_text_equal_to_ancestor_with_other_structure", 0)) > 0 for row in ok),
            "cycle_children_rejected": sum(int(row.get("cycle_children_rejected", 0)) for row in ok),
        }
        if policy in TEXT_POLICIES:
            value.update({
                "dropped_children": sum(int(row.get("dropped_children", 0)) for row in ok),
                "dropped_children_with_other_structure": sum(
                    int(row.get("dropped_children_differing_in_other_key", 0)) for row in ok),
                "roots_with_a_dropped_child_of_other_structure": sum(
                    int(row.get("dropped_children_differing_in_other_key", 0)) > 0 for row in ok),
            })
        if policy == "sibling_text_divergent":
            value["divergent_choices"] = sum(int(row.get("divergent_choices", 0)) for row in ok)
            value["roots_with_a_divergent_choice"] = sum(int(row.get("divergent_choices", 0)) > 0 for row in ok)
        out[policy] = value
    return out


def duplicate_statistics(data: dict[str, Any], paired: list[dict[str, Any]]) -> dict[str, Any]:
    """Duplicates under each key at the nodes that the full policy expanded (every child was run)."""
    rows = [data["by_root"][r["target_id"]]["full"] for r in paired]
    ok = [row for row in rows if row.get("operational_failure") is not True]
    totals = {name: sum(int(row.get(name, 0)) for row in ok) for name in STRUCTURE_COUNTERS}
    children = sum(int(row.get("successful_nonterminal_transitions", 0)) for row in ok)
    return {
        "policy": "full", "roots": len(ok), "expanded_nodes": sum(int(row.get("expanded_nodes", 0)) for row in ok),
        "children_with_goals": children, **totals,
        "share_of_children_duplicating_a_sibling": {
            k: (totals[f"sibling_duplicates_{k}"] / children if children else None) for k in KEYS},
        "roots_with_a_text_group_split_by_structure": sum(
            int(row.get("text_groups_split_by_structure", 0)) > 0 for row in ok),
        "roots_with_a_structure_group_split_by_text": sum(
            int(row.get("structure_groups_split_by_text", 0)) > 0 for row in ok),
        "distinct_states": {"text": sum(int(row.get("unique_observed_endpoint_count", 0)) for row in ok),
                            "struct": sum(int(row.get("unique_observed_structure_count", 0)) for row in ok),
                            "both": sum(int(row.get("unique_observed_both_count", 0)) for row in ok)},
    }


def recompilation(data: dict[str, Any], paired: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    failures = []
    per_policy = {}
    for policy in POLICIES:
        search = sum(r[f"{policy}_search_solved"] for r in paired)
        verified = sum(r[f"{policy}_solved"] for r in paired)
        per_policy[policy] = {"search_solves": search, "recompiled_solves": verified,
                              "recompile_rate": verified / search if search else None}
    for rec in paired:
        control = data["units"].get(control_unit_id(rec["target_id"]))
        if not rec["control_verified"]:
            failures.append({"target_id": rec["target_id"], "kind": "authored_control", "policies": [],
                             "status": control.get("status") if control else "missing",
                             "verdict": control.get("verdict") if control else None,
                             "error": control.get("error") if control else None})
        by_unit: dict[str, list[str]] = {}
        for policy in POLICIES:
            row = data["by_root"][rec["target_id"]][policy]
            if row.get("solved") is True and not rec[f"{policy}_solved"]:
                by_unit.setdefault(data["job_units"].get(row["job_id"], "missing"), []).append(policy)
        for unit_id, policies in by_unit.items():
            unit = data["units"].get(unit_id)
            failures.append({"target_id": rec["target_id"], "kind": "search_proof", "policies": policies,
                             "status": unit.get("status") if unit else "missing",
                             "verdict": unit.get("verdict") if unit else None,
                             "error": unit.get("error") if unit else None})
    value = {
        "controls": len(paired), "controls_recompiled": sum(r["control_verified"] for r in paired),
        "per_policy": per_policy, "units": data["summary"]["units"],
        "search_proof_units": data["summary"]["search_proofs"],
        "search_proof_units_recompiled": data["summary"]["search_proofs_verified"],
        "failures": len(failures),
    }
    return value, failures


def policy_metrics(data: dict[str, Any], paired: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for policy in POLICIES:
        rows = [data["by_root"][r["target_id"]][policy] for r in paired]
        verified = sum(r[f"{policy}_solved"] for r in paired)
        search = sum(r[f"{policy}_search_solved"] for r in paired)
        times = [float(row["time_to_first_proof_seconds_descriptive"]) for row in rows
                 if row.get("solved") is True and row.get("time_to_first_proof_seconds_descriptive") is not None]
        out.append({
            "policy": policy, "pruning_key": rows[0].get("pruning_key") if rows else None, "roots": len(rows),
            "evaluable_roots": sum(row.get("coverage_evaluable") is True for row in rows),
            "operational_failure_roots": sum(row.get("operational_failure") is True for row in rows),
            "solved_roots": verified, "solve_rate": verified / len(rows) if rows else None,
            "solve_rate_wilson_95ci": json.dumps(wilson_interval(verified, len(rows))),
            "multistep_solved_roots": sum(r[f"{policy}_multistep_solved"] for r in paired),
            "search_solved_roots": search,
            "search_multistep_solved_roots": sum(r[f"{policy}_search_multistep_solved"] for r in paired),
            "tactic_invocations": sum(int(row.get("tactic_invocations", 0)) for row in rows),
            "expanded_nodes": sum(int(row.get("expanded_nodes", 0)) for row in rows),
            "policy_timeouts": sum(row.get("stop_reason") == "policy_timeout" for row in rows),
            "tactic_timeouts": sum(int(row.get("tactic_timeouts", 0)) for row in rows),
            "session_restarts": sum(int(row.get("session_restarts", 0)) for row in rows),
            "replayed_tactic_invocations": sum(int(row.get("replayed_tactic_invocations", 0)) for row in rows),
            "session_restart_limit_stops": sum(row.get("stop_reason") == "session_restart_limit" for row in rows),
            "dropped_children": sum(int(row.get("dropped_children", 0)) for row in rows),
            "dropped_children_differing_in_other_key": sum(
                int(row.get("dropped_children_differing_in_other_key", 0)) for row in rows),
            "divergent_choices": sum(int(row.get("divergent_choices", 0)) for row in rows),
            "global_duplicates_dropped": sum(int(row.get("global_duplicates_dropped", 0)) for row in rows),
            "cycle_children_rejected": sum(int(row.get("cycle_children_rejected", 0)) for row in rows),
            "struct_key_unavailable": sum(int(row.get("struct_key_unavailable", 0)) for row in rows),
            "witness_injections": sum(int(row.get("witness_injections", 0)) for row in rows),
            "wall_clock_seconds_descriptive": sum(float(row.get("wall_clock_seconds_descriptive") or 0.0)
                                                  for row in rows),
            "restart_and_replay_seconds_descriptive": sum(
                float(row.get("restart_and_replay_seconds_descriptive") or 0.0) for row in rows),
            "median_time_to_first_proof_seconds_descriptive": statistics.median(times) if times else None,
        })
    return out


def integrity(data: dict[str, Any], paired: list[dict[str, Any]]) -> dict[str, bool]:
    rows = [row for policies in data["by_root"].values() for row in policies.values()]
    recompile_complete = data["summary"].get("complete") is True and all(
        control_unit_id(t) in data["units"] for t in data["design"]["root_order"])
    for row in rows:
        if row.get("solved") is True and row.get("proof"):
            unit_id = data["job_units"].get(row["job_id"])
            recompile_complete = recompile_complete and unit_id == proof_unit_id(row["target_id"], row["proof"]) \
                and unit_id in data["units"]
    return {
        "all_frozen_jobs_have_receipts": len(rows) == len(data["jobs"]) == data["design"]["jobs"],
        "all_roots_have_seven_policies": all(set(p) == set(POLICIES) for p in data["by_root"].values())
                                         and len(data["by_root"]) == data["design"]["roots"],
        "all_attempt_ordinals_one": all(row.get("attempt_ordinal") == 1 for row in rows),
        "zero_scientific_retries": all(row.get("scientific_retry_count") == 0 for row in rows),
        "zero_manual_reconciliation": all(row.get("manual_reconciliation_count") == 0 for row in rows),
        "transition_to_invocation_accounting_exact": all(
            len(row.get("transition_rows") or []) == int(row.get("tactic_invocations", 0)) for row in rows
            if row.get("operational_failure") is not True),
        "restarts_within_limit": all(int(row.get("session_restarts", 0)) <= row["job"]["maximum_session_restarts"]
                                     for row in rows),
        "recompilation_complete": recompile_complete,
    }


def subset_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    value: dict[str, Any] = {"roots": len(rows),
                             "full_multistep_solves": sum(r["full_multistep_solved"] for r in rows)}
    for policy in PRUNING_POLICIES:
        cov = coverage(rows, policy, "verified") if rows else {"losses": 0, "gains": 0, "one_sided_95_upper": None}
        eff = efficiency(rows, policy, bootstrap=False)
        value[policy] = {"losses": cov["losses"], "gains": cov["gains"], "one_sided_95_upper": cov["one_sided_95_upper"],
                         "mean_saving": eff["paired_mean_full_minus_policy_tactic_invocations"],
                         "one_sided_95_lower": eff["one_sided_95_lower"], "complete_pairs": eff["complete_pairs"]}
    return value


def analyze(root: Path, stage: str) -> dict[str, Any]:
    data = load(root, stage)
    paired = paired_rows(data)
    out = root / stage / "analysis"
    atomic_jsonl_dump(paired, out / "paired_root_metrics.jsonl")
    checks = integrity(data, paired)
    integrity_ok = all(checks.values())
    decisions: dict[str, Any] = {}
    for policy in PRUNING_POLICIES:
        eff = efficiency(paired, policy)
        decisions[policy] = {"primary": policy in PRIMARY_POLICIES, "efficiency": eff}
        for level in LEVELS:
            cov = coverage(paired, policy, level)
            decisions[policy][level] = {"coverage": cov}
            if policy in PRIMARY_POLICIES:
                decisions[policy][level]["decision_label"] = decide(policy, integrity_ok, cov, eff)
    comparisons, comparison_rows = {}, []
    for a_policy, b_policy in KEY_COMPARISONS:
        result = key_comparison(data, paired, a_policy, b_policy)
        comparisons[f"{a_policy}_vs_{b_policy}"] = result["summary"]
        comparison_rows += [dict(row, comparison=f"{a_policy}_vs_{b_policy}") for row in result["rows"]]
    atomic_jsonl_dump(comparison_rows, out / "key_comparison.jsonl")
    predictions = {policy: theorem1_prediction(paired, policy) for policy in PRIMARY_POLICIES}
    recompile, failures = recompilation(data, paired)
    atomic_jsonl_dump(failures, out / "recompile_failures.jsonl")
    metrics = policy_metrics(data, paired)
    atomic_csv_dump(metrics, out / "policy_metrics.csv")
    all_rows = [row for policies in data["by_root"].values() for row in policies.values()]
    operational_failures = sum(row.get("operational_failure") is True for row in all_rows)
    struct_unavailable = sum(int(row.get("struct_key_unavailable", 0)) for row in all_rows)
    pilot_go = None
    if stage == "pilot":
        pilot_go = bool(integrity_ok and operational_failures == 0 and struct_unavailable == 0
                        and not data["design"]["requalification_excluded"]
                        and recompile["controls_recompiled"] == recompile["controls"])
    sets = sorted({r["set"] for r in paired})
    with_timeout = [r for r in paired if any(r[f"{policy}_timing_confounded"] for policy in POLICIES)]
    without_timeout = [r for r in paired if r not in with_timeout]
    value = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage,
        "analysis_type": "prospectively frozen paired theorem-root evaluation",
        "design_record_sha256": data["design"]["record_sha256"],
        "roots": len(paired), "jobs": len(data["jobs"]),
        "requalification_excluded": data["design"]["requalification_excluded"],
        "roots_by_set_and_stratum": data["design"]["roots_by_set_and_stratum"],
        "integrity_checks": checks, "analysis_gate": integrity_ok, "operational_failure_jobs": operational_failures,
        "struct_key_unavailable": struct_unavailable,
        "decisions": decisions,
        "decision_labels": {p: decisions[p]["verified"]["decision_label"] for p in PRIMARY_POLICIES},
        "search_level_decision_labels": {p: decisions[p]["search"]["decision_label"] for p in PRIMARY_POLICIES},
        "theorem1_predictions": predictions,
        "by_set": {s: subset_summary([r for r in paired if r["set"] == s]) for s in sets},
        "roots_with_a_timeout_or_restart": {
            "roots": len(with_timeout),
            "list": [{"target_id": r["target_id"],
                      "tactic_timeouts": {policy: r[f"{policy}_tactic_timeouts"] for policy in POLICIES},
                      "session_restarts": {policy: r[f"{policy}_session_restarts"] for policy in POLICIES},
                      "policy_timeouts": [policy for policy in POLICIES if r[f"{policy}_policy_timeout"]]}
                     for r in with_timeout]},
        "without_roots_with_a_timeout_or_restart_descriptive": subset_summary(without_timeout),
        "policy_metrics": metrics,
        "key_comparisons": comparisons,
        "exposure": exposure(data, paired),
        "duplicate_statistics": duplicate_statistics(data, paired),
        "recompilation": recompile,
        "pilot_go": pilot_go,
        "files": {name: file_sha256(out / name) for name in (
            "paired_root_metrics.jsonl", "key_comparison.jsonl", "recompile_failures.jsonl", "policy_metrics.csv")},
        "claim_boundary": [
            "real multi-step LeanDojo proof search; the candidate panel is fixed and holds the authored witness",
            "the result evaluates which children to keep, not proof generation",
            "a solve counts only when the found proof recompiles in its source file without sorry",
            "the structure key is a hash of the structural record; equal keys are equal records up to hash collisions",
            "the next authored step is recognized, and ancestors are compared, by the both key in every policy",
            "the near copies ring_nf, aesop with maxRuleApplications := 16 and constructor <;> try assumption are "
            "not in the generic tactics",
            "wall clock and time to first proof are descriptive",
            "operationally incomplete pairs and roots whose control does not recompile count as losses",
        ],
        "next_step": ("Freeze the formal stage." if stage == "pilot" and pilot_go
                      else "STOP; the pilot did not pass its gate." if stage == "pilot"
                      else "Run the independent audit and export."),
    })
    atomic_json_dump(value, out / "summary.json")
    return value


def brief(value: dict[str, Any]) -> dict[str, Any]:
    out = {k: value[k] for k in ("stage", "roots", "jobs", "analysis_gate", "operational_failure_jobs",
                                 "struct_key_unavailable", "decision_labels", "search_level_decision_labels",
                                 "pilot_go", "next_step")}
    out["integrity_checks"] = value["integrity_checks"]
    out["requalification_excluded"] = len(value["requalification_excluded"])
    out["policies"] = {m["policy"]: {k: m[k] for k in ("solved_roots", "search_solved_roots", "tactic_invocations",
                                                       "expanded_nodes", "policy_timeouts", "session_restarts",
                                                       "dropped_children", "dropped_children_differing_in_other_key")}
                       for m in value["policy_metrics"]}
    out["against_full"] = {p: {"losses": value["decisions"][p]["verified"]["coverage"]["losses"],
                               "gains": value["decisions"][p]["verified"]["coverage"]["gains"],
                               "mean_saving": value["decisions"][p]["efficiency"][
                                   "paired_mean_full_minus_policy_tactic_invocations"],
                               "relative_saving": value["decisions"][p]["efficiency"][
                                   "relative_saving_over_complete_pairs"]}
                           for p in PRUNING_POLICIES}
    out["theorem1_predictions"] = {p: {k: v[k] for k in ("roots_checked", "roots_with_a_timeout_or_restart",
                                                         "prediction_holds", "counts")}
                                   for p, v in value["theorem1_predictions"].items()}
    out["key_comparisons"] = {name: {k: summary[k] for k in (
        "roots_differing_in_solved", "roots_differing_in_tactic_invocations", "mean_extra_tactic_invocations_of_a",
        "children_dropped_by_b_with_other_structure", "roots_where_a_kept_a_member_other_than_the_first")}
        for name, summary in value["key_comparisons"].items()}
    out["exposure"] = value["exposure"]
    out["roots_with_a_timeout_or_restart"] = value["roots_with_a_timeout_or_restart"]["roots"]
    out["recompilation"] = {k: value["recompilation"][k] for k in ("controls", "controls_recompiled", "failures")}
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--stage", required=True, choices=("pilot", "formal"))
    parser.add_argument("--full", action="store_true", help="print the whole summary")
    args = parser.parse_args()
    result = analyze(Path(args.artifact_root).resolve(), args.stage)
    print(json.dumps(result if args.full else brief(result), indent=2, ensure_ascii=False))
