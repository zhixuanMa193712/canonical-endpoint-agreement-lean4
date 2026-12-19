"""Analyze one Exp70 stage at the level of the theorem root.

The unit is the root; the six policies are paired within it. A policy solves a
root when its search found a proof and the proof recompiled
(recompile_exp70.py). The decision is made for sibling_both and for
global_both against full, with the four conditions of Exp62 and Exp68 in
order: integrity, the information gate, coverage noninferiority and
tactic-call efficiency. The same decision is also computed with search-level
solves. Everything else is descriptive: the three other pruning policies
against full, the both key against the text key root by root, the duplicates
under each key at the nodes of the full policy, the recompilation, the
reproduction of the Exp68 receipts by the three text policies, and the two
sets separately.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import zipfile
from pathlib import Path
from typing import Any

from experiment70_protocol import (
    ARTIFACT_ROOT, BOOTSTRAP_REPLICATES, BOOTSTRAP_SEED, COVERAGE_NONINFERIORITY_MARGIN, EFFICIENCY_PAIR_FRACTION,
    EXP68, EXP68_POLICY, INFORMATION_FRACTION, KEY_COMPARISONS, KEYS, MIN_WITNESS_DEPTH, ONE_SIDED_Z, POLICIES,
    PRIMARY_POLICIES, PROTOCOL_VERSION, PRUNING_POLICIES, STRATA, VERSION, assert_sealed, atomic_csv_dump,
    atomic_json_dump, atomic_jsonl_dump, control_unit_id, file_sha256, find_archive, proof_unit_id, read_json,
    read_jsonl, repl_paths, required_count, seal, validate_implementation_locks, validate_repl, wilson_interval,
    wilson_upper,
)

LEVELS = ("verified", "search")
STRUCTURE_COUNTERS = ("sibling_duplicates_text", "sibling_duplicates_struct", "sibling_duplicates_both",
                      "text_groups_split_by_structure", "structure_groups_split_by_text")


def percentile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    low, high = int(math.floor(position)), int(math.ceil(position))
    if low == high:
        return ordered[low]
    return ordered[low] * (high - position) + ordered[high] * (position - low)


def bootstrap_mean(rows: list[dict[str, Any]], field: str) -> list[float] | None:
    """95% interval of the mean, resampling roots within each depth stratum (as Exp62 and Exp68)."""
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
    assert_sealed(design, f"Exp70 {stage} design")
    validate_implementation_locks(design["implementation_locks"])
    if file_sha256(root / stage / "frozen/targets.jsonl") != design["targets_sha256"] or \
            file_sha256(root / stage / "frozen/jobs.jsonl") != design["jobs_sha256"]:
        raise ValueError("Exp70 targets or jobs changed after freezing")
    if design["repl_receipt_sha256"] != file_sha256(repl_paths(root)["receipt"]):
        raise ValueError("the Exp70 REPL receipt changed after freezing")
    validate_repl(root)
    targets = {t["target_id"]: t for t in read_jsonl(root / stage / "frozen/targets.jsonl")}
    jobs = read_jsonl(root / stage / "frozen/jobs.jsonl")
    by_root: dict[str, dict[str, dict[str, Any]]] = {}
    for job in jobs:
        path = root / stage / "execution/jobs" / f"{job['job_id']}.json"
        if not path.is_file():
            raise FileNotFoundError(f"the Exp70 {stage} search is incomplete: {path}")
        row = read_json(path)
        assert_sealed(row, f"Exp70 job {job['job_id']}")
        if row.get("job") != job:
            raise ValueError("an Exp70 receipt differs from its frozen job")
        by_root.setdefault(job["target_id"], {})[job["policy"]] = row
    if set(by_root) != set(design["root_order"]) or set(targets) != set(design["root_order"]):
        raise ValueError("Exp70 root accounting changed")
    summary = read_json(root / stage / "recompile/summary.json")
    assert_sealed(summary, f"Exp70 {stage} recompilation")
    job_units = read_json(root / stage / "recompile/job_units.json")
    assert_sealed(job_units, f"Exp70 {stage} recompilation units")
    if summary["job_units_sha256"] != file_sha256(root / stage / "recompile/job_units.json"):
        raise ValueError("the Exp70 recompilation units changed")
    units: dict[str, dict[str, Any]] = {}
    for path in sorted((root / stage / "recompile/units").glob("*.json")):
        value = read_json(path)
        assert_sealed(value, f"Exp70 recompile {path.stem}")
        units[value["unit_id"]] = value
    return {"design": design, "targets": targets, "jobs": jobs, "by_root": by_root, "summary": summary,
            "job_units": job_units["job_units"], "units": units}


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
        "tactic_invocations": int(row.get("tactic_invocations", 0)),
        "expanded_nodes": int(row.get("expanded_nodes", 0)),
        "evaluable": row.get("coverage_evaluable") is True,
        "operational_failure": row.get("operational_failure") is True,
        "stop_reason": row.get("stop_reason"),
        "policy_timeout": row.get("stop_reason") == "policy_timeout",
        "tactic_timeouts": int(row.get("tactic_timeouts", 0)),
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


def key_comparison(data: dict[str, Any], paired: list[dict[str, Any]], both: str, text: str) -> dict[str, Any]:
    """The both-key policy against the text-key policy, root by root."""
    rows = []
    for rec in paired:
        complete = rec[f"{both}_evaluable"] and rec[f"{text}_evaluable"]
        a, b = data["by_root"][rec["target_id"]][both], data["by_root"][rec["target_id"]][text]
        rows.append({
            "target_id": rec["target_id"], "set": rec["set"], "stratum": rec["stratum"], "complete": complete,
            "both_solved": rec[f"{both}_solved"], "text_solved": rec[f"{text}_solved"],
            "both_search_solved": rec[f"{both}_search_solved"], "text_search_solved": rec[f"{text}_search_solved"],
            "both_tactic_invocations": rec[f"{both}_tactic_invocations"],
            "text_tactic_invocations": rec[f"{text}_tactic_invocations"],
            "both_expanded_nodes": rec[f"{both}_expanded_nodes"], "text_expanded_nodes": rec[f"{text}_expanded_nodes"],
            "text_dropped_children": int(b.get("dropped_children", 0)),
            "text_dropped_children_with_other_structure": int(b.get("dropped_children_differing_in_other_key", 0)),
            "both_dropped_children": int(a.get("dropped_children", 0)),
            "differs_in_solved": complete and rec[f"{both}_solved"] != rec[f"{text}_solved"],
            "differs_in_search_solved": complete and rec[f"{both}_search_solved"] != rec[f"{text}_search_solved"],
            "differs_in_tactic_invocations": complete and rec[f"{both}_tactic_invocations"] != rec[
                f"{text}_tactic_invocations"],
            "timing_confounded": any(rec[f"{p}_policy_timeout"] or rec[f"{p}_tactic_timeouts"] > 0
                                     for p in (both, text)),
        })
    complete = [r for r in rows if r["complete"]]
    extra = [r["both_tactic_invocations"] - r["text_tactic_invocations"] for r in complete]
    summary = {
        "both_policy": both, "text_policy": text, "roots": len(rows), "complete_pairs": len(complete),
        "roots_differing_in_solved": sum(r["differs_in_solved"] for r in rows),
        "both_solves_text_not": sum(r["complete"] and r["both_solved"] and not r["text_solved"] for r in rows),
        "text_solves_both_not": sum(r["complete"] and r["text_solved"] and not r["both_solved"] for r in rows),
        "roots_differing_in_search_solved": sum(r["differs_in_search_solved"] for r in rows),
        "roots_differing_in_tactic_invocations": sum(r["differs_in_tactic_invocations"] for r in rows),
        "mean_extra_tactic_invocations_of_both": statistics.fmean(extra) if extra else None,
        "total_tactic_invocations": {"both": sum(r["both_tactic_invocations"] for r in complete),
                                     "text": sum(r["text_tactic_invocations"] for r in complete)},
        "children_dropped_by_text": sum(r["text_dropped_children"] for r in rows),
        "children_dropped_by_text_with_other_structure": sum(
            r["text_dropped_children_with_other_structure"] for r in rows),
        "roots_where_text_dropped_a_child_with_other_structure": sum(
            r["text_dropped_children_with_other_structure"] > 0 for r in rows),
        "children_dropped_by_both": sum(r["both_dropped_children"] for r in rows),
        "differing_roots": [{k: r[k] for k in ("target_id", "set", "stratum", "both_solved", "text_solved",
                                               "both_tactic_invocations", "text_tactic_invocations",
                                               "text_dropped_children_with_other_structure", "timing_confounded")}
                            for r in rows if r["differs_in_solved"] or r["differs_in_search_solved"]
                            or r["differs_in_tactic_invocations"]],
    }
    return {"summary": summary, "rows": rows}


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


def transition_projection(row: dict[str, Any]) -> list[list[Any]]:
    return [[t.get("expanded_node_ordinal"), t.get("parent_endpoint_key"), t.get("tactic"), t.get("kind"),
             t.get("terminal"), t.get("endpoint_key")] for t in row.get("transition_rows") or []]


REPRODUCED_FIELDS = ("solved", "proof", "tactic_invocations", "expanded_nodes", "stop_reason", "transitions",
                     "endpoint_keys")


def reproduction_projection(row: dict[str, Any]) -> dict[str, Any]:
    return {"solved": row.get("solved") is True, "proof": row.get("proof"),
            "tactic_invocations": row.get("tactic_invocations"), "expanded_nodes": row.get("expanded_nodes"),
            "stop_reason": row.get("stop_reason"), "transitions": transition_projection(row),
            "endpoint_keys": sorted(row.get("unique_observed_endpoint_keys") or [])}


def timing_confounded(row: dict[str, Any]) -> bool:
    return row.get("stop_reason") == "policy_timeout" or int(row.get("tactic_timeouts", 0) or 0) > 0


def tactic_seconds(row: dict[str, Any]) -> float:
    """Time spent in the executed tactics of one search; in Exp70 this includes the structure key."""
    return sum(float(t.get("elapsed_seconds_descriptive") or 0.0) for t in row.get("transition_rows") or [])


def reproduction(data: dict[str, Any], archive_path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """full, sibling_text and global_text against the Exp68 receipts of the same roots."""
    stage = data["design"]["stage"]
    prefix = f"{EXP68['prefix']}{stage}/"
    rows: list[dict[str, Any]] = []
    with zipfile.ZipFile(archive_path) as archive:
        index: dict[tuple[str, str], str] = {}
        for line in archive.read(prefix + "frozen/jobs.jsonl").decode("utf-8").splitlines():
            if line.strip():
                job = json.loads(line)
                index[(job["target_id"], job["policy"])] = job["job_id"]
        for target_id in data["design"]["root_order"]:
            target = data["targets"][target_id]
            for policy, old_policy in EXP68_POLICY.items():
                job_id = index.get((target_id, old_policy))
                if job_id is None:
                    raise ValueError(f"the Exp68 archive has no {old_policy} job for root {target_id}")
                old = json.loads(archive.read(f"{prefix}execution/jobs/{job_id}.json").decode("utf-8"))
                assert_sealed(old, f"Exp68 job {job_id}")
                if old.get("target_id") != target_id or old.get("policy") != old_policy:
                    raise ValueError("an Exp68 receipt does not belong to its job")
                new = data["by_root"][target_id][policy]
                a, b = reproduction_projection(new), reproduction_projection(old)
                agree = {f: a[f] == b[f] for f in REPRODUCED_FIELDS}
                rows.append({
                    "target_id": target_id, "set": target["set"], "stratum": target["stratum"], "policy": policy,
                    "exp68_policy": old_policy, "exp68_job_id": job_id, "agree": agree,
                    "all_agree": all(agree.values()),
                    "timing_confounded": timing_confounded(new) or timing_confounded(old),
                    "exp70_operational_failure": new.get("operational_failure") is True,
                    "exp70_tactic_seconds_descriptive": tactic_seconds(new),
                    "exp68_tactic_seconds_descriptive": tactic_seconds(old),
                    "exp70": {f: a[f] for f in ("solved", "proof", "tactic_invocations", "expanded_nodes",
                                                "stop_reason")},
                    "exp68": {f: b[f] for f in ("solved", "proof", "tactic_invocations", "expanded_nodes",
                                                "stop_reason")},
                    "first_differing_transition": next(
                        (i for i, (x, y) in enumerate(zip(a["transitions"], b["transitions"])) if x != y),
                        None if len(a["transitions"]) == len(b["transitions"])
                        else min(len(a["transitions"]), len(b["transitions"]))),
                })
    roots = sorted({r["target_id"] for r in rows})
    clean = [r for r in rows if not r["timing_confounded"]]
    # The same tactics were run in the same order where everything agrees, so the two times can be compared.
    same = [r for r in rows if r["all_agree"]]
    seconds70 = sum(r["exp70_tactic_seconds_descriptive"] for r in same)
    seconds68 = sum(r["exp68_tactic_seconds_descriptive"] for r in same)
    value = {
        "comparisons": len(rows), "roots": len(roots),
        "agreement": {f: sum(r["agree"][f] for r in rows) for f in REPRODUCED_FIELDS},
        "all_fields_agree": sum(r["all_agree"] for r in rows),
        "by_policy": {p: {"comparisons": sum(r["policy"] == p for r in rows),
                          "all_fields_agree": sum(r["policy"] == p and r["all_agree"] for r in rows)}
                      for p in EXP68_POLICY},
        "timing_confounded_comparisons": len(rows) - len(clean),
        "comparisons_without_timeouts": len(clean),
        "comparisons_without_timeouts_all_fields_agree": sum(r["all_agree"] for r in clean),
        "solved_changes": sum(not r["agree"]["solved"] for r in rows),
        "tactic_seconds_where_all_fields_agree_descriptive": {
            "comparisons": len(same), "exp70": seconds70, "exp68": seconds68,
            "exp70_over_exp68": seconds70 / seconds68 if seconds68 > 0 else None},
        "differing": [{"target_id": r["target_id"], "policy": r["policy"], "timing_confounded": r["timing_confounded"],
                       "fields": [f for f in REPRODUCED_FIELDS if not r["agree"][f]]}
                      for r in rows if not r["all_agree"]],
        "descriptive": True,
    }
    return value, rows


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
            "dropped_children": sum(int(row.get("dropped_children", 0)) for row in rows),
            "dropped_children_differing_in_other_key": sum(
                int(row.get("dropped_children_differing_in_other_key", 0)) for row in rows),
            "global_duplicates_dropped": sum(int(row.get("global_duplicates_dropped", 0)) for row in rows),
            "struct_key_unavailable": sum(int(row.get("struct_key_unavailable", 0)) for row in rows),
            "structure_nodes_visited": sum(int(row.get("structure_nodes_visited", 0)) for row in rows),
            "largest_structure_nodes_of_a_state": max(
                (int(t.get("struct_visited") or 0) for row in rows for t in row.get("transition_rows") or []),
                default=0),
            "fresh_lean_session_processes_observed": sum(row.get("fresh_lean_session_process") is True for row in rows),
            "wall_clock_seconds_descriptive": sum(float(row.get("wall_clock_seconds_descriptive") or 0.0)
                                                  for row in rows),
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
        "all_roots_have_six_policies": all(set(p) == set(POLICIES) for p in data["by_root"].values())
                                       and len(data["by_root"]) == data["design"]["roots"],
        "all_attempt_ordinals_one": all(row.get("attempt_ordinal") == 1 for row in rows),
        "zero_scientific_retries": all(row.get("scientific_retry_count") == 0 for row in rows),
        "zero_manual_reconciliation": all(row.get("manual_reconciliation_count") == 0 for row in rows),
        "transition_to_invocation_accounting_exact": all(
            len(row.get("transition_rows") or []) == int(row.get("tactic_invocations", 0)) for row in rows
            if row.get("operational_failure") is not True),
        "recompilation_complete": recompile_complete,
    }


def subset_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    value: dict[str, Any] = {"roots": len(rows),
                             "full_multistep_solves": sum(r["full_multistep_solved"] for r in rows)}
    for policy in PRUNING_POLICIES:
        cov = coverage(rows, policy, "verified")
        eff = efficiency(rows, policy, bootstrap=False)
        value[policy] = {"losses": cov["losses"], "gains": cov["gains"], "one_sided_95_upper": cov["one_sided_95_upper"],
                         "mean_saving": eff["paired_mean_full_minus_policy_tactic_invocations"],
                         "one_sided_95_lower": eff["one_sided_95_lower"], "complete_pairs": eff["complete_pairs"]}
    return value


def analyze(root: Path, stage: str, exp68_results: str | None = None) -> dict[str, Any]:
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
    for both, text in KEY_COMPARISONS:
        result = key_comparison(data, paired, both, text)
        comparisons[f"{both}_vs_{text}"] = result["summary"]
        comparison_rows += [dict(row, comparison=f"{both}_vs_{text}") for row in result["rows"]]
    atomic_jsonl_dump(comparison_rows, out / "key_comparison.jsonl")
    recompile, failures = recompilation(data, paired)
    atomic_jsonl_dump(failures, out / "recompile_failures.jsonl")
    archive = find_archive(EXP68["results_name"], exp68_results)
    if file_sha256(archive) != EXP68["results_sha256"] or data["design"]["exp68_results"]["sha256"] != EXP68["results_sha256"]:
        raise ValueError(f"not the Exp68 results archive: {archive}")
    repro, repro_rows = reproduction(data, archive)
    atomic_jsonl_dump(repro_rows, out / "reproduction.jsonl")
    metrics = policy_metrics(data, paired)
    atomic_csv_dump(metrics, out / "policy_metrics.csv")
    all_rows = [row for policies in data["by_root"].values() for row in policies.values()]
    operational_failures = sum(row.get("operational_failure") is True for row in all_rows)
    struct_unavailable = sum(int(row.get("struct_key_unavailable", 0)) for row in all_rows)
    pilot_go = None
    if stage == "pilot":
        pilot_go = bool(integrity_ok and operational_failures == 0 and struct_unavailable == 0
                        and recompile["controls_recompiled"] == recompile["controls"]
                        and repro["comparisons_without_timeouts_all_fields_agree"] == repro[
                            "comparisons_without_timeouts"])
    sets = sorted({r["set"] for r in paired})
    # LeanDojo does not resynchronize after a tactic exceeds its time limit: later answers of that
    # search may belong to earlier tactics. Roots with any timeout are listed and also left out once.
    with_timeout = [r for r in paired if any(r[f"{policy}_policy_timeout"] or r[f"{policy}_tactic_timeouts"] > 0
                                             for policy in POLICIES)]
    without_timeout = [r for r in paired if r not in with_timeout]
    value = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage,
        "analysis_type": "prospectively frozen paired theorem-root evaluation",
        "design_record_sha256": data["design"]["record_sha256"],
        "roots": len(paired), "jobs": len(data["jobs"]),
        "roots_by_set_and_stratum": data["design"]["roots_by_set_and_stratum"],
        "integrity_checks": checks, "analysis_gate": integrity_ok, "operational_failure_jobs": operational_failures,
        "struct_key_unavailable": struct_unavailable,
        "decisions": decisions,
        "decision_labels": {p: decisions[p]["verified"]["decision_label"] for p in PRIMARY_POLICIES},
        "search_level_decision_labels": {p: decisions[p]["search"]["decision_label"] for p in PRIMARY_POLICIES},
        "by_set": {s: subset_summary([r for r in paired if r["set"] == s]) for s in sets},
        "roots_with_a_timeout": {
            "roots": len(with_timeout),
            "list": [{"target_id": r["target_id"],
                      "tactic_timeouts": {policy: r[f"{policy}_tactic_timeouts"] for policy in POLICIES},
                      "policy_timeouts": [policy for policy in POLICIES if r[f"{policy}_policy_timeout"]]}
                     for r in with_timeout]},
        "without_roots_with_a_timeout_descriptive": subset_summary(without_timeout),
        "policy_metrics": metrics,
        "key_comparisons": comparisons,
        "duplicate_statistics": duplicate_statistics(data, paired),
        "recompilation": recompile,
        "reproduction_of_exp68": repro,
        "pilot_go": pilot_go,
        "files": {name: file_sha256(out / name) for name in (
            "paired_root_metrics.jsonl", "key_comparison.jsonl", "recompile_failures.jsonl",
            "reproduction.jsonl", "policy_metrics.csv")},
        "claim_boundary": [
            "real multi-step LeanDojo proof search; the candidate panel is fixed and holds the authored witness",
            "the result evaluates which children to keep, not proof generation",
            "a solve counts only when the found proof recompiles in its source file without sorry",
            "the structure key is a hash of the structural record; equal keys are equal records up to hash collisions",
            "in every policy a child whose text key equals that of an ancestor is rejected, as in Exp62 and Exp68",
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
    out["policies"] = {m["policy"]: {k: m[k] for k in ("solved_roots", "search_solved_roots", "tactic_invocations",
                                                       "expanded_nodes", "policy_timeouts", "dropped_children",
                                                       "dropped_children_differing_in_other_key")}
                       for m in value["policy_metrics"]}
    out["against_full"] = {p: {"losses": value["decisions"][p]["verified"]["coverage"]["losses"],
                               "gains": value["decisions"][p]["verified"]["coverage"]["gains"],
                               "mean_saving": value["decisions"][p]["efficiency"][
                                   "paired_mean_full_minus_policy_tactic_invocations"],
                               "relative_saving": value["decisions"][p]["efficiency"][
                                   "relative_saving_over_complete_pairs"]}
                           for p in PRUNING_POLICIES}
    out["key_comparisons"] = {name: {k: summary[k] for k in (
        "roots_differing_in_solved", "roots_differing_in_tactic_invocations", "mean_extra_tactic_invocations_of_both",
        "children_dropped_by_text", "children_dropped_by_text_with_other_structure")}
        for name, summary in value["key_comparisons"].items()}
    out["duplicate_statistics"] = {k: value["duplicate_statistics"][k] for k in (
        "children_with_goals", "sibling_duplicates_text", "sibling_duplicates_struct", "sibling_duplicates_both",
        "text_groups_split_by_structure", "structure_groups_split_by_text")}
    out["roots_with_a_timeout"] = value["roots_with_a_timeout"]["roots"]
    out["without_roots_with_a_timeout"] = {p: {k: value["without_roots_with_a_timeout_descriptive"][p][k]
                                               for k in ("losses", "gains", "mean_saving")} for p in PRUNING_POLICIES}
    out["recompilation"] = {k: value["recompilation"][k] for k in ("controls", "controls_recompiled", "failures")}
    out["reproduction_of_exp68"] = {k: value["reproduction_of_exp68"][k] for k in (
        "comparisons", "all_fields_agree", "timing_confounded_comparisons",
        "comparisons_without_timeouts", "comparisons_without_timeouts_all_fields_agree", "solved_changes", "by_policy",
        "tactic_seconds_where_all_fields_agree_descriptive")}
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--stage", required=True, choices=("pilot", "formal"))
    parser.add_argument("--exp68-results", help="default MZX/exports/ or MZX/" + EXP68["results_name"])
    parser.add_argument("--full", action="store_true", help="print the whole summary")
    args = parser.parse_args()
    result = analyze(Path(args.artifact_root).resolve(), args.stage, args.exp68_results)
    print(json.dumps(result if args.full else brief(result), indent=2, ensure_ascii=False))
