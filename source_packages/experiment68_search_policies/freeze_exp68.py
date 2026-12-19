"""Freeze the Exp68 pilot or formal stage before any of its search runs.

The freeze refuses unless the frame and the requalification are complete and
unchanged, and, for the formal stage, the pilot passed its gate. It records
the environment (LeanDojo version, mathlib commit, toolchain, Lean and Lake
versions), the eligible roots in frame order, one job per root and policy in
the root's frozen cyclic policy order, the budgets, the seeds, the analysis
plan and the SHA-256 of every package file. An existing design is never
overwritten.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
from pathlib import Path
from typing import Any

from experiment68_protocol import (
    ARTIFACT_ROOT, BENCHMARK_SHA256, BOOTSTRAP_REPLICATES, BOOTSTRAP_SEED, COVERAGE_NONINFERIORITY_MARGIN,
    EFFICIENCY_PAIR_FRACTION, EXP62, INFORMATION_FRACTION, LEAN_DOJO_VERSION, MATHLIB_REPO, MAX_EXPANDED_NODES,
    MAX_SEARCH_DEPTH, MAX_TACTIC_INVOCATIONS, POLICIES, POLICY_ORDER_SEED, POLICY_TIMEOUT_SECONDS,
    PROTOCOL_VERSION, RANDOM_POLICY_SEED, RANDOM_REPRESENTATIVE_SEED, RECOMPILE_TIMEOUT_SECONDS, REPO_COMMIT,
    STRATA, TACTIC_TIMEOUT_SECONDS, TOOLCHAIN, VERSION, assert_sealed, atomic_json_dump, atomic_jsonl_dump,
    file_sha256, implementation_locks, json_sha256, policy_order, read_json, read_jsonl, seal,
)

ANALYSIS_PLAN = {
    "unit": "theorem root; the six policies are paired within a root",
    "primary_roots": "all formal roots; the two sets (exp62_confirmation, exp62_unused_qualified) are reported separately",
    "solved": "a policy solves a root when the search found a proof and that proof recompiles in its source file "
              "with no error, no sorry, and #print axioms without sorryAx; search-level solves are reported too",
    "coverage": "for effect_aware and for global_merge: a loss is a root that full solves and the policy does not; "
                "an operationally incomplete pair counts as a loss, and so does a root whose authored control does "
                "not recompile; one-sided 95% Wilson upper bound of the loss fraction against the margin 0.05",
    "multiplicity": "effect_aware and global_merge are decided separately, each at the one-sided 0.05 level, "
                    "without adjustment; both decisions are reported",
    "search_level_secondary": "the same four conditions with search-level solves (no recompilation), as in Exp62",
    "information_gate": "full solves at least 48/64 of the roots in at least two steps (ceil(n * 48 / 64))",
    "efficiency": "paired actual tactic invocations, full minus policy, over complete pairs; at least "
                  "ceil(n * 60 / 64) pairs and a positive one-sided 95% lower bound (normal approximation); "
                  "95% bootstrap interval of the mean, resampling roots within the two depth strata, 20,000 times",
    "decision": "the four conditions of Exp62, in order: integrity, information gate, coverage noninferiority, "
                "efficiency",
    "random_representative": "roots where random_representative and effect_aware differ in solved (after "
                             "recompilation) or in actual tactic invocations, all listed; a root is informative "
                             "when the representative differed from the first member at least once; roots with "
                             "a policy timeout or a tactic timeout in either run are flagged as timing-confounded",
    "recompilation": "rate of recompiled proofs per policy over its search-level solves; the authored witness, "
                     "written back the same way, is the control of every root",
    "reproduction": "for the 64 Exp62 confirmation roots (and the pilot roots) and the four Exp62 policies: "
                    "agreement with the archived Exp62 receipts in solved, proof, actual tactic invocations, "
                    "expanded nodes, stop reason, the sequence of executed tactics with their results, and the "
                    "observed endpoint keys (descriptive)",
    "pilot_gate": "pilot_go when the integrity checks pass, no pilot job failed operationally, and the authored "
                  "control of every pilot root recompiles; the pilot outcomes are descriptive",
    "descriptive_only": ["wall clock", "time to first proof", "head_dedup and fixed_budget_random"],
}


def tool_versions(repo: Path) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, command in (("lean", ["lake", "env", "lean", "--version"]), ("lake", ["lake", "--version"])):
        try:
            proc = subprocess.run(command, cwd=repo, capture_output=True, text=True, timeout=600)
            out[name] = (proc.stdout or proc.stderr).strip()[:300]
        except Exception as error:  # recorded, checked below
            out[name] = f"unavailable: {type(error).__name__}: {error}"[:300]
    return out


def environment() -> dict[str, Any]:
    from experiment68_dojo import canonical_repo, environment_receipt, load_lean_dojo
    api = load_lean_dojo()
    repo = canonical_repo(api)
    receipt = environment_receipt(api, repo)
    path = Path(MATHLIB_REPO).expanduser().resolve()
    toolchain = (path / "lean-toolchain").read_text(encoding="utf-8").strip()
    versions = tool_versions(path)
    if receipt["lean_dojo_version"] != LEAN_DOJO_VERSION:
        raise ValueError(f"LeanDojo {receipt['lean_dojo_version']} is not {LEAN_DOJO_VERSION}")
    if receipt["repository_commit"] != REPO_COMMIT or toolchain != TOOLCHAIN:
        raise ValueError("the traced mathlib4 checkout is not at the frozen commit and toolchain")
    if "4.10.0-rc1" not in versions["lean"]:
        raise ValueError(f"lake env lean is not Lean v4.10.0-rc1: {versions['lean']}")
    return dict(receipt, toolchain=toolchain, tool_versions=versions)


def freeze(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    stage = args.stage
    design_path = root / stage / "frozen/design.json"
    if design_path.exists():
        raise FileExistsError(f"Exp68 {stage} already frozen: {design_path}")
    frame = read_json(root / "frame/receipt.json")
    assert_sealed(frame, "Exp68 frame receipt")
    requal = read_json(root / "requalification/summary.json")
    assert_sealed(requal, "Exp68 requalification summary")
    if requal.get("complete") is not True or requal["frame_receipt_sha256"] != file_sha256(root / "frame/receipt.json"):
        raise ValueError("the requalification is incomplete or belongs to another frame")
    pilot_summary_sha = None
    if stage == "formal":
        pilot = read_json(root / "pilot/analysis/summary.json")
        assert_sealed(pilot, "Exp68 pilot analysis")
        if pilot.get("pilot_go") is not True:
            raise ValueError("the Exp68 pilot did not pass its gate")
        pilot_summary_sha = file_sha256(root / "pilot/analysis/summary.json")
    all_targets = read_jsonl(root / f"frame/targets_{stage}.jsonl")
    if file_sha256(root / f"frame/targets_{stage}.jsonl") != frame[f"targets_{stage}_sha256"]:
        raise ValueError("Exp68 targets changed after the frame was built")
    eligible = set(requal["eligible"][stage])
    targets = [t for t in all_targets if t["target_id"] in eligible]
    if not targets:
        raise ValueError(f"no eligible {stage} root")
    env = environment()
    jobs = []
    for target in targets:
        order = policy_order(target["target_id"])
        for position, policy in enumerate(order, start=1):
            job = {
                "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage,
                "target_id": target["target_id"], "theorem_id": target["theorem_id"], "set": target["set"],
                "stratum": target["stratum"], "policy": policy, "policy_execution_position": position,
                "policy_order": order, "job_id": json_sha256([stage, target["target_id"], policy])[:24],
                "maximum_search_depth": MAX_SEARCH_DEPTH, "maximum_expanded_nodes": MAX_EXPANDED_NODES,
                "maximum_tactic_invocations": MAX_TACTIC_INVOCATIONS, "policy_timeout_seconds": POLICY_TIMEOUT_SECONDS,
                "tactic_timeout_seconds": TACTIC_TIMEOUT_SECONDS,
                "candidate_panel_sha256": target["candidate_panel_sha256"], "witness_injection_disclosed": True,
                "scientific_retry_permitted": False,
            }
            job["job_identity_sha256"] = json_sha256(job)
            jobs.append(job)
    atomic_jsonl_dump(targets, root / stage / "frozen/targets.jsonl")
    atomic_jsonl_dump(jobs, root / stage / "frozen/jobs.jsonl")
    value = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage,
        "frozen_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "environment": env, "exp62_results": {"name": EXP62["results_name"], "sha256": EXP62["results_sha256"]},
        "benchmark_sha256": BENCHMARK_SHA256,
        "frame_receipt_sha256": file_sha256(root / "frame/receipt.json"),
        "requalification_summary_sha256": file_sha256(root / "requalification/summary.json"),
        "pilot_analysis_sha256": pilot_summary_sha,
        "roots": len(targets), "root_order": [t["target_id"] for t in targets],
        "roots_by_set_and_stratum": {s: {st: sum(t["set"] == s and t["stratum"] == st for t in targets)
                                         for st in STRATA} for s in sorted({t["set"] for t in targets})},
        "excluded_by_requalification": [e for e in requal["excluded"] if e["stage"] == stage],
        "targets_sha256": file_sha256(root / stage / "frozen/targets.jsonl"),
        "jobs": len(jobs), "jobs_sha256": file_sha256(root / stage / "frozen/jobs.jsonl"),
        "policies": list(POLICIES), "policy_execution": "one job at a time; the six policies of a root in its "
                                                        "frozen cyclic order; no retries",
        "budgets": {"maximum_search_depth": MAX_SEARCH_DEPTH, "maximum_expanded_nodes": MAX_EXPANDED_NODES,
                    "maximum_tactic_invocations": MAX_TACTIC_INVOCATIONS,
                    "policy_timeout_seconds": POLICY_TIMEOUT_SECONDS, "tactic_timeout_seconds": TACTIC_TIMEOUT_SECONDS,
                    "recompile_timeout_seconds": RECOMPILE_TIMEOUT_SECONDS},
        "seeds": {"fixed_budget_random": RANDOM_POLICY_SEED, "policy_order": POLICY_ORDER_SEED,
                  "random_representative": RANDOM_REPRESENTATIVE_SEED, "bootstrap": BOOTSTRAP_SEED,
                  "bootstrap_replicates": BOOTSTRAP_REPLICATES},
        "thresholds": {"noninferiority_margin": COVERAGE_NONINFERIORITY_MARGIN,
                       "information_fraction": list(INFORMATION_FRACTION),
                       "efficiency_pair_fraction": list(EFFICIENCY_PAIR_FRACTION)},
        "analysis_plan": ANALYSIS_PLAN, "implementation_locks": implementation_locks(),
    })
    atomic_json_dump(value, design_path)
    print(json.dumps({k: value[k] for k in ("stage", "roots", "jobs", "roots_by_set_and_stratum",
                                            "excluded_by_requalification")} | {
        "design_sha256": file_sha256(design_path), "lean": env["tool_versions"]["lean"]}, indent=2))
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--stage", required=True, choices=("pilot", "formal"))
    freeze(parser.parse_args())
