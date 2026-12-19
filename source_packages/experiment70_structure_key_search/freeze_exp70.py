"""Freeze the Exp70 pilot or formal stage before any of its searches runs.

The freeze refuses unless the frame and the REPL build are complete and
unchanged, and, for the formal stage, the pilot passed its gate. It records
the environment (LeanDojo version, mathlib commit, toolchain, Lean and Lake
versions), the REPL build receipt, the roots in the order of Exp68, one job
per root and policy in the root's frozen cyclic policy order, the budgets, the
seeds, the analysis plan and the SHA-256 of every package file. An existing
design is never overwritten.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
from pathlib import Path
from typing import Any

from experiment70_protocol import (
    ARTIFACT_ROOT, BOOTSTRAP_REPLICATES, BOOTSTRAP_SEED, COVERAGE_NONINFERIORITY_MARGIN, EFFICIENCY_PAIR_FRACTION,
    EXP68, EXP68_POLICY, INFORMATION_FRACTION, KEY_COMPARISONS, LEAN_DOJO_VERSION, LEAN_VERSION_MARK, MATHLIB_REPO,
    MAX_EXPANDED_NODES, MAX_SEARCH_DEPTH, MAX_TACTIC_INVOCATIONS, POLICIES, POLICY_KEY, POLICY_ORDER_SEED,
    POLICY_TIMEOUT_SECONDS, PRIMARY_POLICIES, PROTOCOL_VERSION, RECOMPILE_TIMEOUT_SECONDS, REPO_COMMIT, STRATA,
    TACTIC_TIMEOUT_SECONDS, TOOLCHAIN, VERSION, assert_sealed, atomic_json_dump, atomic_jsonl_dump, file_sha256,
    implementation_locks, json_sha256, policy_order, read_json, read_jsonl, repl_paths, seal, validate_repl,
)

ANALYSIS_PLAN = {
    "unit": "theorem root; the six policies are paired within a root",
    "question": "does pruning duplicate children that are equal in text and in structure lose proofs that full "
                "expansion finds, and how many tactic calls does it save",
    "primary_policies": list(PRIMARY_POLICIES),
    "solved": "a policy solves a root when the search found a proof and that proof recompiles in its source file "
              "with no error, no sorry, and #print axioms without sorryAx; search-level solves are reported too",
    "coverage": "for sibling_both and for global_both: a loss is a root that full solves and the policy does not; "
                "an operationally incomplete pair counts as a loss, and so does a root whose authored control does "
                "not recompile; one-sided 95% Wilson upper bound of the loss fraction against the margin 0.05",
    "multiplicity": "sibling_both and global_both are decided separately, each at the one-sided 0.05 level, "
                    "without adjustment; both decisions are reported",
    "information_gate": "full solves at least 48/64 of the roots in at least two steps (ceil(n * 48 / 64))",
    "efficiency": "paired actual tactic invocations, full minus policy, over complete pairs; at least "
                  "ceil(n * 60 / 64) pairs and a positive one-sided 95% lower bound (normal approximation); "
                  "95% bootstrap interval of the mean, resampling roots within the two depth strata, 20,000 times",
    "decision": "the four conditions of Exp62 and Exp68, in order: integrity, information gate, coverage "
                "noninferiority, efficiency",
    "search_level_secondary": "the same four conditions with search-level solves (no recompilation)",
    "descriptive_policies": "sibling_text, global_text and sibling_struct: losses, gains and savings against full, "
                            "computed the same way, without a decision",
    "key_comparison": "sibling_both against sibling_text and global_both against global_text, root by root: "
                      "solved (after recompilation), tactic invocations and expanded nodes; every differing root "
                      "is listed",
    "duplicate_statistics": "from the full policy, which runs every child: at every expanded node, the children "
                            "that repeat an earlier sibling under each key, the text groups that hold several "
                            "structure keys and the structure groups that hold several text keys",
    "reproduction": "full, sibling_text and global_text repeat the Exp68 policies full, effect_aware and "
                    "global_merge; agreement with the archived Exp68 receipts in solved, proof, actual tactic "
                    "invocations, expanded nodes, stop reason, the sequence of executed tactics with their results "
                    "and text keys, and the observed text keys; a comparison is flagged as timing-confounded when "
                    "either run had a policy timeout or a tactic timeout; where all fields agree, the time "
                    "spent in the executed tactics is compared with Exp68, which shows the cost of the "
                    "structure key (descriptive)",
    "timeouts": "LeanDojo does not resynchronize after a tactic exceeds its time limit, so later answers of "
                "that search may belong to earlier tactics; this is left as in Exp62 and Exp68; roots where any "
                "policy had a tactic timeout or the policy timeout are listed, and losses and savings are also "
                "reported without them (descriptive)",
    "structure_key_failures": "a state whose structure key could not be computed (an exception, an expression "
                              "nested deeper than 1,000, or more than 200,000 expression nodes to visit) gets a "
                              "key of its own, so it is never pruned under the structure or the both key; the "
                              "count is reported",
    "pilot_gate": "pilot_go when the integrity checks pass, no pilot job failed operationally, the authored "
                  "control of every pilot root recompiles, no structure key failed, and every comparison with "
                  "the Exp68 pilot receipts that is not timing-confounded agrees in all fields",
    "descriptive_only": ["wall clock", "time to first proof", "sibling_text", "global_text", "sibling_struct"],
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
    from experiment70_dojo import canonical_repo, check_lean_dojo_api, environment_receipt, load_lean_dojo
    api = load_lean_dojo()
    check_lean_dojo_api(api)
    repo = canonical_repo(api)
    receipt = environment_receipt(api, repo)
    path = Path(MATHLIB_REPO).expanduser().resolve()
    toolchain = (path / "lean-toolchain").read_text(encoding="utf-8").strip()
    versions = tool_versions(path)
    if receipt["lean_dojo_version"] != LEAN_DOJO_VERSION:
        raise ValueError(f"LeanDojo {receipt['lean_dojo_version']} is not {LEAN_DOJO_VERSION}")
    if receipt["repository_commit"] != REPO_COMMIT or toolchain != TOOLCHAIN:
        raise ValueError("the traced mathlib4 checkout is not at the frozen commit and toolchain")
    if LEAN_VERSION_MARK not in versions["lean"]:
        raise ValueError(f"lake env lean is not Lean v{LEAN_VERSION_MARK}: {versions['lean']}")
    return dict(receipt, toolchain=toolchain, tool_versions=versions)


def freeze(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    stage = args.stage
    design_path = root / stage / "frozen/design.json"
    if design_path.exists():
        raise FileExistsError(f"Exp70 {stage} already frozen: {design_path}")
    frame = read_json(root / "frame/receipt.json")
    assert_sealed(frame, "Exp70 frame receipt")
    repl = validate_repl(root)
    pilot_summary_sha = None
    if stage == "formal":
        pilot = read_json(root / "pilot/analysis/summary.json")
        assert_sealed(pilot, "Exp70 pilot analysis")
        if pilot.get("pilot_go") is not True:
            raise ValueError("the Exp70 pilot did not pass its gate")
        pilot_design = read_json(root / "pilot/frozen/design.json")
        if pilot_design["repl_receipt_sha256"] != file_sha256(repl_paths(root)["receipt"]):
            raise ValueError("the REPL was rebuilt after the pilot")
        pilot_summary_sha = file_sha256(root / "pilot/analysis/summary.json")
    targets_path = root / f"frame/targets_{stage}.jsonl"
    if file_sha256(targets_path) != frame[f"targets_{stage}_sha256"]:
        raise ValueError("Exp70 targets changed after the frame was built")
    targets = read_jsonl(targets_path)
    env = environment()
    if repl["lean_version"] != env["tool_versions"]["lean"]:
        raise ValueError("the REPL was built with another Lean than the one of the checkout")
    jobs = []
    for target in targets:
        order = policy_order(target["target_id"])
        for position, policy in enumerate(order, start=1):
            job = {
                "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage,
                "target_id": target["target_id"], "theorem_id": target["theorem_id"], "set": target["set"],
                "stratum": target["stratum"], "policy": policy, "pruning_key": POLICY_KEY.get(policy),
                "policy_execution_position": position, "policy_order": order,
                "job_id": json_sha256([PROTOCOL_VERSION, stage, target["target_id"], policy])[:24],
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
        "environment": env, "exp68_results": {"name": EXP68["results_name"], "sha256": EXP68["results_sha256"]},
        "frame_receipt_sha256": file_sha256(root / "frame/receipt.json"),
        "repl_receipt_sha256": file_sha256(repl_paths(root)["receipt"]),
        "repl": {k: repl[k] for k in ("original_repl_sha256", "original_repl_is_reference", "patch_lines",
                                      "package_structure_source_sha256", "files", "lean_version")},
        "pilot_analysis_sha256": pilot_summary_sha,
        "roots": len(targets), "root_order": [t["target_id"] for t in targets],
        "roots_by_set_and_stratum": {s: {st: sum(t["set"] == s and t["stratum"] == st for t in targets)
                                         for st in STRATA} for s in sorted({t["set"] for t in targets})},
        "targets_sha256": file_sha256(root / stage / "frozen/targets.jsonl"),
        "jobs": len(jobs), "jobs_sha256": file_sha256(root / stage / "frozen/jobs.jsonl"),
        "policies": list(POLICIES), "policy_keys": POLICY_KEY, "exp68_policy_repeated": EXP68_POLICY,
        "key_comparisons": [list(pair) for pair in KEY_COMPARISONS],
        "policy_execution": "one job at a time; the six policies of a root in its frozen cyclic order; no retries",
        "common_search_rules": "breadth first; the registered next authored step at rank four, recognized by the "
                               "text key of the node; a child whose text key equals that of an ancestor is "
                               "rejected; these rules are the same in every policy",
        "budgets": {"maximum_search_depth": MAX_SEARCH_DEPTH, "maximum_expanded_nodes": MAX_EXPANDED_NODES,
                    "maximum_tactic_invocations": MAX_TACTIC_INVOCATIONS,
                    "policy_timeout_seconds": POLICY_TIMEOUT_SECONDS, "tactic_timeout_seconds": TACTIC_TIMEOUT_SECONDS,
                    "recompile_timeout_seconds": RECOMPILE_TIMEOUT_SECONDS},
        "seeds": {"policy_order": POLICY_ORDER_SEED, "bootstrap": BOOTSTRAP_SEED,
                  "bootstrap_replicates": BOOTSTRAP_REPLICATES},
        "thresholds": {"noninferiority_margin": COVERAGE_NONINFERIORITY_MARGIN,
                       "information_fraction": list(INFORMATION_FRACTION),
                       "efficiency_pair_fraction": list(EFFICIENCY_PAIR_FRACTION)},
        "analysis_plan": ANALYSIS_PLAN, "implementation_locks": implementation_locks(),
    })
    atomic_json_dump(value, design_path)
    print(json.dumps({k: value[k] for k in ("stage", "roots", "jobs", "roots_by_set_and_stratum")} | {
        "design_sha256": file_sha256(design_path), "lean": env["tool_versions"]["lean"],
        "original_repl_is_reference": repl["original_repl_is_reference"]}, indent=2))
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--stage", required=True, choices=("pilot", "formal"))
    freeze(parser.parse_args())
