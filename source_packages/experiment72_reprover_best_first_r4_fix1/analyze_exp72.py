"""Analyze one Exp72 stage at the level of the theorem root.

The unit is the root; the three policies are paired within it. A policy solves
a root when its search found a proof and the proof recompiled
(recompile_exp72.py). The decision is made for both against none with four
conditions in order: integrity, the information gate (none solves at least 60
roots in two or more steps), coverage noninferiority over the roots none solves
(and every incomplete pair), and tactic-call efficiency. The same decision is
also computed with search-level solves. text is descriptive.

Correction fix1 (see experiment72_fix1.py). On the fix1 root the analysis checks
the frozen locks and the fix1 receipt instead of the plain code locks, and adds
the two supplementary coverage analyses written into the plan on 2026-11-23, at
root 187 of 640. They are reported beside the frozen decision, which stands.
- Excluding the roots where every policy stopped with an operational failure
  at the same tactic invocation, within the first expansion of the root (before
  the policies could differ); the frozen rule otherwise.
- Counting a loss only where none completed and solved the root.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import statistics
from pathlib import Path
from typing import Any

from experiment72_protocol import (
    ARTIFACT_ROOT, BOOTSTRAP_REPLICATES, BOOTSTRAP_SEED, COVERAGE_NONINFERIORITY_MARGIN, EFFICIENCY_PAIR_FRACTION,
    INFORMATION_MINIMUM_MULTISTEP_SOLVES, MIN_MULTISTEP, ONE_SIDED_Z, POLICIES, PRIMARY_POLICY, PROTOCOL_VERSION,
    VERSION, assert_sealed, atomic_csv_dump, atomic_json_dump, atomic_jsonl_dump, file_sha256, proof_unit_id,
    proposal_path, read_json, read_jsonl, repl_paths, required_count, seal, validate_implementation_locks,
    validate_repl, wilson_interval, wilson_upper,
)
from experiment72_fix1 import FIX1_ROOT, check_frozen_locks, lock_mode

LEVELS = ("verified", "search")
BASELINE = "none"
COMPARED = ("text", "both")


def percentile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    low, high = int(math.floor(position)), int(math.ceil(position))
    if low == high:
        return ordered[low]
    return ordered[low] * (high - position) + ordered[high] * (position - low)


def bootstrap_mean(values: list[float]) -> list[float] | None:
    if not values:
        return None
    rng = random.Random(BOOTSTRAP_SEED)
    estimates = [statistics.fmean(rng.choice(values) for _ in values) for _ in range(BOOTSTRAP_REPLICATES)]
    return [percentile(estimates, 0.025), percentile(estimates, 0.975)]


def load(root: Path, stage: str) -> dict[str, Any]:
    design = read_json(root / stage / "frozen/design.json")
    assert_sealed(design, f"Exp72 {stage} design")
    try:
        validate_implementation_locks(design["implementation_locks"])
    except ValueError:
        check_frozen_locks(design)  # a fix1 root; analyze() has checked its receipt
    if file_sha256(root / stage / "frozen/targets.jsonl") != design["targets_sha256"] or \
            file_sha256(root / stage / "frozen/jobs.jsonl") != design["jobs_sha256"]:
        raise ValueError("Exp72 targets or jobs changed after freezing")
    if design["repl_receipt_sha256"] != file_sha256(repl_paths()["receipt"]):
        raise ValueError("the Exp70 REPL receipt changed after freezing")
    validate_repl()
    targets = {t["target_id"]: t for t in read_jsonl(root / stage / "frozen/targets.jsonl")}
    jobs = read_jsonl(root / stage / "frozen/jobs.jsonl")
    by_root: dict[str, dict[str, dict[str, Any]]] = {}
    for job in jobs:
        path = root / stage / "execution/jobs" / f"{job['job_id']}.json"
        if not path.is_file():
            raise FileNotFoundError(f"the Exp72 {stage} search is incomplete: {path}")
        row = read_json(path)
        assert_sealed(row, f"Exp72 job {job['job_id']}")
        if row.get("job") != job:
            raise ValueError("an Exp72 receipt differs from its frozen job")
        by_root.setdefault(job["target_id"], {})[job["policy"]] = row
    if set(by_root) != set(design["root_order"]) or set(targets) != set(design["root_order"]):
        raise ValueError("Exp72 root accounting changed")
    summary = read_json(root / stage / "recompile/summary.json")
    assert_sealed(summary, f"Exp72 {stage} recompilation")
    job_units = read_json(root / stage / "recompile/job_units.json")
    assert_sealed(job_units, f"Exp72 {stage} recompilation units")
    if summary["job_units_sha256"] != file_sha256(root / stage / "recompile/job_units.json"):
        raise ValueError("the Exp72 recompilation units changed")
    units: dict[str, dict[str, Any]] = {}
    for path in sorted((root / stage / "recompile/units").glob("*.json")):
        value = read_json(path)
        assert_sealed(value, f"Exp72 recompile {path.stem}")
        units[value["unit_id"]] = value
    return {"design": design, "targets": targets, "jobs": jobs, "by_root": by_root, "summary": summary,
            "job_units": job_units["job_units"], "units": units}


def timing_confounded(row: dict[str, Any]) -> bool:
    return (row.get("stop_reason") in ("policy_timeout", "session_restart_limit")
            or int(row.get("tactic_timeouts", 0) or 0) > 0 or int(row.get("session_restarts", 0) or 0) > 0)


def view(row: dict[str, Any], unit: dict[str, Any] | None) -> dict[str, Any]:
    search_solved = row.get("solved") is True
    verified = search_solved and unit is not None and unit.get("verified") is True
    length = row.get("proof_length")
    return {
        "search_solved": search_solved, "solved": verified,
        "search_multistep_solved": search_solved and (length or 0) >= MIN_MULTISTEP,
        "multistep_solved": verified and (length or 0) >= MIN_MULTISTEP,
        "proof_length": length, "proof": row.get("proof"),
        "tactic_invocations": int(row.get("tactic_invocations", 0)), "expansions": int(row.get("expansions", 0)),
        "evaluable": row.get("coverage_evaluable") is True,
        "operational_failure": row.get("operational_failure") is True, "stop_reason": row.get("stop_reason"),
        "timing_confounded": timing_confounded(row),
        "merged_children": int(row.get("merged_children", 0)),
        "merged_children_with_other_structure": int(row.get("merged_children_with_other_structure", 0)),
        "merged_children_with_other_raw_text": int(row.get("merged_children_with_other_raw_text", 0)),
        "recompile_verified": unit.get("verified") if unit else None,
        "lean_seconds": float(row.get("policy_clock_seconds_descriptive") or 0.0),
        "wall_clock_seconds": float(row.get("wall_clock_seconds_descriptive") or 0.0),
    }


def paired_rows(data: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for target_id in data["design"]["root_order"]:
        target, policies = data["targets"][target_id], data["by_root"][target_id]
        views = {p: view(policies[p], data["units"].get(data["job_units"].get(policies[p]["job_id"], "")))
                 for p in POLICIES}
        rec: dict[str, Any] = {"target_id": target_id, "theorem_id": target["theorem_id"]}
        for policy, v in views.items():
            rec.update({f"{policy}_{k}": x for k, x in v.items()})
        base = views[BASELINE]
        for policy in COMPARED:
            v = views[policy]
            complete = base["evaluable"] and v["evaluable"]
            for level in LEVELS:
                solved = "solved" if level == "verified" else "search_solved"
                in_denominator = (not complete) or base[solved]
                rec[f"{policy}_{level}_in_coverage"] = in_denominator
                rec[f"{policy}_{level}_loss"] = in_denominator and not (complete and v[solved])
                rec[f"{policy}_{level}_gain"] = complete and v[solved] and not base[solved]
            rec[f"{policy}_efficiency_complete"] = complete
            rec[f"{policy}_call_saving"] = base["tactic_invocations"] - v["tactic_invocations"] if complete else None
            both_solved = complete and base["search_solved"] and v["search_solved"]
            rec[f"{policy}_jointly_solved"] = both_solved
            rec[f"{policy}_calls_to_proof_saving"] = (base["tactic_invocations"] - v["tactic_invocations"]
                                                      if both_solved else None)
            rec[f"{policy}_same_proof"] = both_solved and base["proof"] == v["proof"]
        out.append(rec)
    return out


def coverage(rows: list[dict[str, Any]], policy: str, level: str) -> dict[str, Any]:
    denominator = [r for r in rows if r[f"{policy}_{level}_in_coverage"]]
    losses = sum(r[f"{policy}_{level}_loss"] for r in rows)
    n = len(denominator)
    upper = wilson_upper(losses, n) if n else None
    key = "none_multistep_solved" if level == "verified" else "none_search_multistep_solved"
    multistep = sum(r[key] for r in rows)
    return {
        "roots": len(rows), "coverage_denominator": n, "losses": losses,
        "gains": sum(r[f"{policy}_{level}_gain"] for r in rows), "loss_fraction": losses / n if n else None,
        "one_sided_95_upper": upper, "noninferiority_margin": COVERAGE_NONINFERIORITY_MARGIN,
        "coverage_gate": upper is not None and upper <= COVERAGE_NONINFERIORITY_MARGIN,
        "none_multistep_solves": multistep, "information_gate_minimum": INFORMATION_MINIMUM_MULTISTEP_SOLVES,
        "information_gate": multistep >= INFORMATION_MINIMUM_MULTISTEP_SOLVES,
        "loss_roots": [r["target_id"] for r in rows if r[f"{policy}_{level}_loss"]],
        "gain_roots": [r["target_id"] for r in rows if r[f"{policy}_{level}_gain"]],
    }


def efficiency(rows: list[dict[str, Any]], policy: str) -> dict[str, Any]:
    complete = [r for r in rows if r[f"{policy}_efficiency_complete"]]
    savings = [float(r[f"{policy}_call_saving"]) for r in complete]
    mean = statistics.fmean(savings) if savings else None
    sd = statistics.stdev(savings) if len(savings) >= 2 else None
    lower = mean - ONE_SIDED_Z * sd / math.sqrt(len(savings)) if mean is not None and sd else None
    if mean is not None and sd == 0:
        lower = mean
    needed = required_count(len(rows), EFFICIENCY_PAIR_FRACTION)
    base_calls = sum(int(r["none_tactic_invocations"]) for r in complete)
    joint = [float(r[f"{policy}_calls_to_proof_saving"]) for r in rows if r[f"{policy}_jointly_solved"]]
    return {
        "complete_pairs": len(complete), "minimum_complete_pairs": needed,
        "paired_mean_none_minus_policy_tactic_invocations": mean, "paired_saving_standard_deviation": sd,
        "one_sided_95_lower": lower, "bootstrap_95ci": bootstrap_mean(savings),
        "relative_saving_over_complete_pairs": sum(savings) / base_calls if savings and base_calls else None,
        "efficiency_gate": len(complete) >= needed and lower is not None and lower > 0,
        "jointly_solved_roots": len(joint),
        "jointly_solved_mean_saving_of_calls_to_the_proof": statistics.fmean(joint) if joint else None,
        "jointly_solved_same_proof": sum(r[f"{policy}_same_proof"] for r in rows),
    }


def decide(integrity_ok: bool, cov: dict[str, Any], eff: dict[str, Any]) -> str:
    if not integrity_ok:
        return "invalid"
    if not cov["information_gate"]:
        return "insufficient_multistep_solve_information"
    if not cov["coverage_gate"]:
        return "both_coverage_noninferiority_failed"
    if eff["efficiency_gate"]:
        return "both_coverage_and_tactic_call_efficiency_confirmed"
    return "both_coverage_confirmed_efficiency_not_confirmed"


def proposal_consistency(root: Path, data: dict[str, Any]) -> dict[str, Any]:
    """Every expansion used the proposal file of its text key, unchanged."""
    problems, expansions, files = [], 0, set()
    stage = data["design"]["stage"]
    for target_id, policies in data["by_root"].items():
        for policy, row in policies.items():
            for e in row.get("expansion_rows") or []:
                expansions += 1
                path = proposal_path(root, stage, target_id, e["text_key"])
                files.add(path)
                if not path.is_file() or file_sha256(path) != e["proposal_file_sha256"]:
                    problems.append({"target_id": target_id, "policy": policy, "expansion": e["expansion_ordinal"]})
    generated = sum(int(r.get("proposal_files_generated", 0)) for p in data["by_root"].values() for r in p.values())
    return {"expansions": expansions, "proposal_files": len(files), "proposal_files_generated_by_searches": generated,
            "problems": problems[:50], "consistent": not problems}


def integrity(data: dict[str, Any], proposals_ok: bool) -> dict[str, bool]:
    rows = [row for policies in data["by_root"].values() for row in policies.values()]
    recompile_complete = data["summary"].get("complete") is True
    for row in rows:
        if row.get("solved") is True and row.get("proof"):
            unit_id = data["job_units"].get(row["job_id"])
            recompile_complete = recompile_complete and unit_id == proof_unit_id(row["target_id"], row["proof"]) \
                and unit_id in data["units"]
    return {
        "all_frozen_jobs_have_receipts": len(rows) == len(data["jobs"]) == data["design"]["jobs"],
        "all_roots_have_three_policies": all(set(p) == set(POLICIES) for p in data["by_root"].values())
                                         and len(data["by_root"]) == data["design"]["roots"],
        "all_attempt_ordinals_one": all(row.get("attempt_ordinal") == 1 for row in rows),
        "zero_scientific_retries": all(row.get("scientific_retry_count") == 0 for row in rows),
        "zero_manual_reconciliation": all(row.get("manual_reconciliation_count") == 0 for row in rows),
        "transition_to_invocation_accounting_exact": all(
            len(row.get("transition_rows") or []) == int(row.get("tactic_invocations", 0)) for row in rows
            if row.get("operational_failure") is not True),
        "no_authored_step_used": all(row.get("authored_steps_used") is not True for row in rows),
        "every_expansion_used_its_proposal_file": proposals_ok,
        "recompilation_complete": recompile_complete,
    }


def policy_metrics(data: dict[str, Any], paired: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for policy in POLICIES:
        rows = [data["by_root"][r["target_id"]][policy] for r in paired]
        verified = sum(r[f"{policy}_solved"] for r in paired)
        times = [float(row["time_to_first_proof_lean_seconds_descriptive"]) for row in rows
                 if row.get("solved") is True and row.get("time_to_first_proof_lean_seconds_descriptive") is not None]
        total = lambda name: sum(int(row.get(name, 0)) for row in rows)  # noqa: E731
        out.append({
            "policy": policy, "roots": len(rows), "operational_failure_roots": sum(
                row.get("operational_failure") is True for row in rows),
            "solved_roots": verified, "solve_rate": verified / len(rows) if rows else None,
            "solve_rate_wilson_95ci": json.dumps(wilson_interval(verified, len(rows))),
            "multistep_solved_roots": sum(r[f"{policy}_multistep_solved"] for r in paired),
            "search_solved_roots": sum(r[f"{policy}_search_solved"] for r in paired),
            "tactic_invocations": total("tactic_invocations"), "expansions": total("expansions"),
            "blocked_proposals": total("blocked_proposals"), "nodes_created": total("nodes_created"),
            "merged_children": total("merged_children"),
            "merged_children_with_other_structure": total("merged_children_with_other_structure"),
            "merged_children_with_other_raw_text": total("merged_children_with_other_raw_text"),
            "cycle_children_rejected": total("cycle_children_rejected"),
            "proposal_files_generated": total("proposal_files_generated"),
            "proposal_files_reused": total("proposal_files_reused"),
            "tactic_timeouts": total("tactic_timeouts"), "session_restarts": total("session_restarts"),
            "struct_key_unavailable": total("struct_key_unavailable"),
            "stops": {reason: sum(row.get("stop_reason") == reason for row in rows) for reason in sorted(
                {str(row.get("stop_reason")) for row in rows})},
            "generation_seconds_descriptive": sum(float(row.get("generation_seconds_descriptive") or 0.0) for row in rows),
            "lean_seconds_descriptive": sum(float(row.get("policy_clock_seconds_descriptive") or 0.0) for row in rows),
            "wall_clock_seconds_descriptive": sum(float(row.get("wall_clock_seconds_descriptive") or 0.0) for row in rows),
            "median_time_to_first_proof_lean_seconds_descriptive": statistics.median(times) if times else None,
        })
    return out


def text_vs_both(paired: list[dict[str, Any]]) -> dict[str, Any]:
    complete = [r for r in paired if r["text_evaluable"] and r["both_evaluable"]]
    differ = [r for r in complete if r["text_solved"] != r["both_solved"]
              or r["text_tactic_invocations"] != r["both_tactic_invocations"]]
    return {
        "complete_pairs": len(complete),
        "roots_differing_in_solved": sum(r["text_solved"] != r["both_solved"] for r in complete),
        "text_solves_both_not": sum(r["text_solved"] and not r["both_solved"] for r in complete),
        "both_solves_text_not": sum(r["both_solved"] and not r["text_solved"] for r in complete),
        "roots_differing_in_tactic_invocations": sum(
            r["text_tactic_invocations"] != r["both_tactic_invocations"] for r in complete),
        "roots_where_text_merged_a_child_of_other_structure": sum(
            r["text_merged_children_with_other_structure"] > 0 for r in paired),
        "differing_roots": [{k: r[k] for k in ("target_id", "text_solved", "both_solved", "text_tactic_invocations",
                                               "both_tactic_invocations", "text_merged_children_with_other_structure")}
                            for r in differ],
    }


def before_divergence(r: dict[str, Any]) -> bool:
    """Every policy stopped with an operational failure at the same call count, within the root's first expansion."""
    return (all(r[f"{p}_operational_failure"] for p in POLICIES)
            and len({r[f"{p}_tactic_invocations"] for p in POLICIES}) == 1
            and all(r[f"{p}_expansions"] <= 1 for p in POLICIES))


def supplementary(paired: list[dict[str, Any]], integrity_ok: bool, decisions: dict[str, Any]) -> dict[str, Any]:
    """The two supplementary coverage analyses of 2026-11-23 (post hoc; the frozen decision stands)."""
    excluded = [r for r in paired if before_divergence(r)]
    kept = [r for r in paired if not before_divergence(r)]
    out: dict[str, Any] = {
        "status": "post hoc, written 2026-11-23 at root 187 of 640 before the rest of the formal data; "
                  "reported beside the frozen decision, which stands",
        "roots_excluded_before_divergence": [r["target_id"] for r in excluded],
        "incomplete_roots": [{"target_id": r["target_id"],
                              **{p: {"stop_reason": r[f"{p}_stop_reason"], "tactic_invocations": r[f"{p}_tactic_invocations"],
                                     "expansions": r[f"{p}_expansions"], "operational_failure": r[f"{p}_operational_failure"]}
                                 for p in POLICIES}}
                             for r in paired if any(r[f"{p}_operational_failure"] for p in POLICIES)],
    }
    for policy in COMPARED:
        eff = decisions[policy]["efficiency"]
        out[policy] = {}
        for level in LEVELS:
            frozen = decisions[policy][level]["coverage"]
            s1 = coverage(kept, policy, level)
            solved = "solved" if level == "verified" else "search_solved"
            base = [r for r in paired if r["none_evaluable"] and r[f"none_{solved}"]]
            lost = [r for r in base if not (r[f"{policy}_evaluable"] and r[f"{policy}_{solved}"])]
            upper = wilson_upper(len(lost), len(base)) if base else None
            gate = upper is not None and upper <= COVERAGE_NONINFERIORITY_MARGIN
            out[policy][level] = {
                "excluding_failures_before_divergence": {
                    k: s1[k] for k in ("roots", "coverage_denominator", "losses", "gains", "loss_fraction",
                                       "one_sided_95_upper", "coverage_gate", "loss_roots")},
                "losses_only_where_none_completed_and_solved": {
                    "coverage_denominator": len(base), "losses": len(lost),
                    "loss_fraction": len(lost) / len(base) if base else None, "one_sided_95_upper": upper,
                    "coverage_gate": gate, "loss_roots": [r["target_id"] for r in lost],
                    "incomplete_loss_roots": [r["target_id"] for r in lost if not r[f"{policy}_evaluable"]]},
            }
            if policy == PRIMARY_POLICY:
                out[policy][level]["excluding_failures_before_divergence"]["decision_label"] = decide(
                    integrity_ok, s1, eff)
                out[policy][level]["losses_only_where_none_completed_and_solved"]["decision_label"] = decide(
                    integrity_ok, {"information_gate": frozen["information_gate"], "coverage_gate": gate}, eff)
    return out


def analyze(root: Path, stage: str) -> dict[str, Any]:
    receipt = lock_mode(root, stage)
    data = load(root, stage)
    paired = paired_rows(data)
    out = root / stage / "analysis"
    atomic_jsonl_dump(paired, out / "paired_root_metrics.jsonl")
    proposals = proposal_consistency(root, data)
    checks = integrity(data, proposals["consistent"])
    integrity_ok = all(checks.values())
    decisions: dict[str, Any] = {}
    for policy in COMPARED:
        eff = efficiency(paired, policy)
        decisions[policy] = {"primary": policy == PRIMARY_POLICY, "efficiency": eff}
        for level in LEVELS:
            cov = coverage(paired, policy, level)
            decisions[policy][level] = {"coverage": cov}
            if policy == PRIMARY_POLICY:
                decisions[policy][level]["decision_label"] = decide(integrity_ok, cov, eff)
    metrics = policy_metrics(data, paired)
    atomic_csv_dump(metrics, out / "policy_metrics.csv")
    rows = [row for policies in data["by_root"].values() for row in policies.values()]
    failures = sum(row.get("operational_failure") is True for row in rows)
    pilot_go = None
    if stage == "pilot":
        pilot_go = bool(integrity_ok and failures == 0)
    confounded = [r for r in paired if any(r[f"{p}_timing_confounded"] for p in POLICIES)]
    value = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage,
        "analysis_type": "prospectively frozen paired theorem-root evaluation",
        "design_record_sha256": data["design"]["record_sha256"], "roots": len(paired), "jobs": len(data["jobs"]),
        "integrity_checks": checks, "analysis_gate": integrity_ok, "operational_failure_jobs": failures,
        "decisions": decisions,
        "decision_label": decisions[PRIMARY_POLICY]["verified"]["decision_label"],
        "search_level_decision_label": decisions[PRIMARY_POLICY]["search"]["decision_label"],
        "text_vs_both": text_vs_both(paired),
        "proposal_consistency": proposals,
        "policy_metrics": metrics,
        "recompilation": {"units": data["summary"]["units"], "search_proofs": data["summary"]["search_proofs"],
                          "search_proofs_verified": data["summary"]["search_proofs_verified"],
                          "per_policy": {p: {"search_solves": sum(r[f"{p}_search_solved"] for r in paired),
                                             "recompiled_solves": sum(r[f"{p}_solved"] for r in paired)}
                                         for p in POLICIES}},
        "roots_with_a_timeout_or_restart": [r["target_id"] for r in confounded],
        "supplementary_post_hoc": supplementary(paired, integrity_ok, decisions),
        "fix1_receipt_sha256": file_sha256(root / "fix/fix1_receipt.json") if receipt is not None else None,
        "pilot_go": pilot_go,
        "files": {name: file_sha256(out / name) for name in ("paired_root_metrics.jsonl", "policy_metrics.csv")},
        "claim_boundary": [
            "best-first search with the ReProver tactic generator (beam search, 64 beams) and no authored step",
            "Theorem 1 covers breadth-first search; this result is empirical",
            "proposals are cached per root and text key, so equal keys get equal candidates in every policy",
            "a solve counts only when the found proof recompiles in its source file without sorry",
            "operationally incomplete pairs count as losses",
            "two supplementary coverage analyses (post hoc, 2026-11-23) are reported beside the frozen decision",
            "Lean time, generation time and wall clock are descriptive",
        ],
        "next_step": ("Freeze the formal stage." if stage == "pilot" and pilot_go
                      else "STOP; the pilot did not pass its gate." if stage == "pilot"
                      else "Run the independent audit and export."),
    })
    atomic_json_dump(value, out / "summary.json")
    return value


def brief(value: dict[str, Any]) -> dict[str, Any]:
    out = {k: value[k] for k in ("stage", "roots", "jobs", "analysis_gate", "operational_failure_jobs",
                                 "decision_label", "search_level_decision_label", "pilot_go", "next_step")}
    out["integrity_checks"] = value["integrity_checks"]
    out["policies"] = {m["policy"]: {k: m[k] for k in ("solved_roots", "multistep_solved_roots", "tactic_invocations",
                                                       "expansions", "merged_children",
                                                       "merged_children_with_other_structure", "stops")}
                       for m in value["policy_metrics"]}
    out["against_none"] = {p: {"losses": d["verified"]["coverage"]["losses"],
                               "coverage_denominator": d["verified"]["coverage"]["coverage_denominator"],
                               "one_sided_95_upper": d["verified"]["coverage"]["one_sided_95_upper"],
                               "gains": d["verified"]["coverage"]["gains"],
                               "mean_saving": d["efficiency"]["paired_mean_none_minus_policy_tactic_invocations"],
                               "one_sided_95_lower": d["efficiency"]["one_sided_95_lower"]}
                           for p, d in value["decisions"].items()}
    out["text_vs_both"] = {k: v for k, v in value["text_vs_both"].items() if k != "differing_roots"}
    sup = value["supplementary_post_hoc"]
    out["supplementary_post_hoc"] = {
        "roots_excluded_before_divergence": len(sup["roots_excluded_before_divergence"]),
        "incomplete_roots": len(sup["incomplete_roots"]),
        **{f"{p}_{level}_{name}": {k: v[k] for k in ("coverage_denominator", "losses", "one_sided_95_upper",
                                                      "coverage_gate", "decision_label") if k in v}
           for p in COMPARED for level in LEVELS for name, v in sup[p][level].items()}}
    out["proposal_consistency"] = {k: v for k, v in value["proposal_consistency"].items() if k != "problems"}
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(FIX1_ROOT if FIX1_ROOT.exists() else ARTIFACT_ROOT))
    parser.add_argument("--stage", required=True, choices=("pilot", "formal"))
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    result = analyze(Path(args.artifact_root).resolve(), args.stage)
    print(json.dumps(result if args.full else brief(result), indent=2, ensure_ascii=False))
