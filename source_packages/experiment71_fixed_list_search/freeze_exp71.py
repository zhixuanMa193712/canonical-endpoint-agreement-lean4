"""Freeze the Exp71 pilot or formal stage before any of its searches runs.

The freeze refuses unless the frame is unchanged, the stage is requalified, the
Exp70 REPL build is the recorded one, and, for the formal stage, the pilot
passed its gate. It records the environment, the REPL receipt, the qualified
roots in frame order and the roots left out by the requalification, one job per
root and policy in the root's frozen cyclic policy order, the budgets, the
seeds, the thresholds, the analysis plan and the SHA-256 of every package file.
An existing design is never overwritten.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
from pathlib import Path
from typing import Any

from experiment71_protocol import (
    ANCESTOR_KEY, ARTIFACT_ROOT, BOOTSTRAP_REPLICATES, BOOTSTRAP_SEED, COVERAGE_NONINFERIORITY_MARGIN,
    EFFICIENCY_PAIR_FRACTION, EXP68, INFORMATION_FRACTION, KEY_COMPARISONS, LEAN_DOJO_VERSION, LEAN_VERSION_MARK,
    MATHLIB_REPO, MAX_EXPANDED_NODES, MAX_SEARCH_DEPTH, MAX_SESSION_RESTARTS, MAX_TACTIC_INVOCATIONS, POLICIES,
    POLICY_KEY, POLICY_ORDER_SEED, POLICY_TIMEOUT_SECONDS, PRIMARY_POLICIES, PROTOCOL_VERSION,
    RECOMPILE_TIMEOUT_SECONDS, REMOVED_GENERIC_TACTICS, REPO_COMMIT, STRATA, TACTIC_TIMEOUT_SECONDS, TOOLCHAIN,
    VERSION, WITNESS_KEY, assert_sealed, atomic_json_dump, atomic_jsonl_dump, file_sha256, implementation_locks,
    json_sha256, policy_order, read_json, read_jsonl, repl_paths, required_count, seal, validate_repl,
)

ANALYSIS_PLAN = {
    "unit": "theorem root; the seven policies are paired within a root",
    "roots": "the roots of the stage that passed the requalification; the roots left out and the reason are "
             "listed in the design",
    "question": "with the near copies removed, the authored step recognized by the both key and children rejected "
                "only when their both key equals an ancestor's, does pruning duplicate children that are equal in "
                "text and in structure lose proofs that full expansion finds, and how many tactic calls does it save",
    "primary_policies": list(PRIMARY_POLICIES),
    "solved": "a policy solves a root when the search found a proof and that proof recompiles in its source file "
              "with no error, no sorry, and #print axioms without sorryAx; search-level solves are reported too",
    "coverage": "for sibling_both and for global_both: a loss is a root that full solves and the policy does not; "
                "an operationally incomplete pair counts as a loss, and so does a root whose authored control does "
                "not recompile; one-sided 95% Wilson upper bound of the loss fraction against the margin 0.05",
    "multiplicity": "sibling_both and global_both are decided separately, each at the one-sided 0.05 level, "
                    "without adjustment; both decisions are reported",
    "information_gate": "full solves at least ceil(n * 48 / 64) of the n roots in at least two steps",
    "efficiency": "paired actual tactic invocations, full minus policy, over complete pairs; at least "
                  "ceil(n * 60 / 64) pairs and a positive one-sided 95% lower bound (normal approximation); "
                  "95% bootstrap interval of the mean, resampling roots within the two depth strata, 20,000 times",
    "decision": "the four conditions of Exp62, Exp68 and Exp70, in order: integrity, information gate, coverage "
                "noninferiority, efficiency",
    "search_level_secondary": "the same four conditions with search-level solves (no recompilation)",
    "secondary_prediction": "Theorem 1 of the manuscript, for sibling_both and for global_both, at every root that "
                            "full solves (after recompilation) where neither search had a tactic timeout, a session "
                            "restart or the policy timeout: the policy solves the root, uses no more tactic "
                            "invocations and no more expanded nodes than full, and finds the same proof; every "
                            "exception is listed; the roots with timeouts are reported separately",
    "descriptive_policies": "sibling_text, sibling_text_divergent, sibling_struct and global_text: losses, gains "
                            "and savings against full, computed the same way, without a decision",
    "divergent_test": "sibling_text_divergent against sibling_text, root by root: solved, tactic invocations and "
                      "expanded nodes; the roots where the divergent policy kept a member other than the first "
                      "(the effective number of roots at which the test could show a difference) are counted",
    "key_comparison": "sibling_both against sibling_text and global_both against global_text, root by root; every "
                      "differing root is listed",
    "exposure": "for every text policy, the dropped children whose structure differs from the kept one, and the "
                "roots with at least one; in every policy, the children whose text key equals an ancestor's while "
                "their both key does not (Exp70 rejected them)",
    "duplicate_statistics": "from the full policy, which runs every child: at every expanded node, the children "
                            "that repeat an earlier sibling under each key and the split groups",
    "timeouts": "after a tactic timeout the session is reopened and the path replayed before the next tactic; "
                "replayed tactics are not charged to the budget and the time is not charged to the policy clock; "
                "roots with any timeout or restart are listed, and losses and savings are also reported without "
                "them (descriptive)",
    "structure_key_failures": "a state whose structure key could not be computed gets a key of its own, so it is "
                              "never pruned under the structure or the both key; the count is reported",
    "pilot_gate": "pilot_go when the integrity checks pass, every pilot root passed the requalification, no "
                  "pilot job failed operationally, the authored control of every pilot root recompiles, and no "
                  "structure key failed",
    "descriptive_only": ["wall clock", "time to first proof", "sibling_text", "sibling_text_divergent",
                         "global_text", "sibling_struct"],
}


def tool_versions(repo: Path) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, command in (("lean", ["lake", "env", "lean", "--version"]), ("lake", ["lake", "--version"])):
        try:
            proc = subprocess.run(command, cwd=repo, capture_output=True, text=True, timeout=600)
            out[name] = (proc.stdout or proc.stderr).strip()[:300]
        except Exception as error:
            out[name] = f"unavailable: {type(error).__name__}: {error}"[:300]
    return out


def environment() -> dict[str, Any]:
    from experiment71_dojo import canonical_repo, check_lean_dojo_api, environment_receipt, load_lean_dojo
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
        raise FileExistsError(f"Exp71 {stage} already frozen: {design_path}")
    frame = read_json(root / "frame/receipt.json")
    assert_sealed(frame, "Exp71 frame receipt")
    if file_sha256(root / f"frame/targets_{stage}.jsonl") != frame[f"targets_{stage}_sha256"]:
        raise ValueError("Exp71 frame targets changed after the frame was built")
    requalification = read_json(root / "requalification" / stage / "summary.json")
    assert_sealed(requalification, f"Exp71 {stage} requalification")
    targets_path = root / "requalification" / stage / "targets.jsonl"
    if file_sha256(targets_path) != requalification["targets_sha256"]:
        raise ValueError("Exp71 requalified targets changed")
    repl = validate_repl()
    pilot_summary_sha = None
    if stage == "formal":
        pilot = read_json(root / "pilot/analysis/summary.json")
        assert_sealed(pilot, "Exp71 pilot analysis")
        if pilot.get("pilot_go") is not True:
            raise ValueError("the Exp71 pilot did not pass its gate")
        pilot_summary_sha = file_sha256(root / "pilot/analysis/summary.json")
    targets = read_jsonl(targets_path)
    if not targets:
        raise ValueError(f"no Exp71 {stage} root passed the requalification")
    for target in targets:
        assert_sealed(target, f"Exp71 target {target['target_id']}")
        if target["candidate_panel_sha256"] != json_sha256(target["candidate_panel"]) or any(
                t in target["candidate_panel"] and t not in target["authored_witness_tactics"]
                for t in REMOVED_GENERIC_TACTICS):
            raise ValueError("an Exp71 panel holds a near copy")
    env = environment()
    if repl["lean_version"] != env["tool_versions"]["lean"]:
        raise ValueError("the Exp70 REPL was built with another Lean than the one of the checkout")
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
                "tactic_timeout_seconds": TACTIC_TIMEOUT_SECONDS, "maximum_session_restarts": MAX_SESSION_RESTARTS,
                "candidate_panel_sha256": target["candidate_panel_sha256"], "witness_injection_disclosed": True,
                "witness_recognized_by": WITNESS_KEY, "ancestor_rejection_key": ANCESTOR_KEY,
                "scientific_retry_permitted": False,
            }
            job["job_identity_sha256"] = json_sha256(job)
            jobs.append(job)
    atomic_jsonl_dump(targets, root / stage / "frozen/targets.jsonl")
    atomic_jsonl_dump(jobs, root / stage / "frozen/jobs.jsonl")
    n = len(targets)
    value = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage,
        "frozen_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "environment": env, "exp68_results": {"name": EXP68["results_name"], "sha256": EXP68["results_sha256"]},
        "frame_receipt_sha256": file_sha256(root / "frame/receipt.json"),
        "requalification_summary_sha256": file_sha256(root / "requalification" / stage / "summary.json"),
        "requalification_excluded": requalification["excluded"],
        "repl_receipt_sha256": file_sha256(repl_paths()["receipt"]), "repl_root": str(repl_paths()["base"]),
        "repl": {k: repl[k] for k in ("original_repl_sha256", "original_repl_is_reference", "patch_lines",
                                      "package_structure_source_sha256", "files", "lean_version")},
        "pilot_analysis_sha256": pilot_summary_sha,
        "roots": n, "root_order": [t["target_id"] for t in targets],
        "roots_by_set_and_stratum": {s: {st: sum(t["set"] == s and t["stratum"] == st for t in targets)
                                         for st in STRATA} for s in sorted({t["set"] for t in targets})},
        "targets_sha256": file_sha256(root / stage / "frozen/targets.jsonl"),
        "jobs": len(jobs), "jobs_sha256": file_sha256(root / stage / "frozen/jobs.jsonl"),
        "policies": list(POLICIES), "policy_keys": POLICY_KEY,
        "key_comparisons": [list(pair) for pair in KEY_COMPARISONS],
        "removed_generic_tactics": list(REMOVED_GENERIC_TACTICS),
        "policy_execution": "one job at a time; the seven policies of a root in its frozen cyclic order; no retries",
        "common_search_rules": "breadth first; the reduced panel of the root; the registered next authored step at "
                               "rank four, recognized by the both key of the node; a child whose both key equals "
                               "that of an ancestor is rejected; after a tactic timeout a fresh session is opened "
                               "and the path replayed before the next tactic; these rules are the same in every "
                               "policy",
        "budgets": {"maximum_search_depth": MAX_SEARCH_DEPTH, "maximum_expanded_nodes": MAX_EXPANDED_NODES,
                    "maximum_tactic_invocations": MAX_TACTIC_INVOCATIONS,
                    "policy_timeout_seconds": POLICY_TIMEOUT_SECONDS, "tactic_timeout_seconds": TACTIC_TIMEOUT_SECONDS,
                    "maximum_session_restarts": MAX_SESSION_RESTARTS,
                    "recompile_timeout_seconds": RECOMPILE_TIMEOUT_SECONDS},
        "seeds": {"policy_order": POLICY_ORDER_SEED, "bootstrap": BOOTSTRAP_SEED,
                  "bootstrap_replicates": BOOTSTRAP_REPLICATES},
        "thresholds": {"noninferiority_margin": COVERAGE_NONINFERIORITY_MARGIN,
                       "information_fraction": list(INFORMATION_FRACTION),
                       "information_gate_minimum": required_count(n, INFORMATION_FRACTION),
                       "efficiency_pair_fraction": list(EFFICIENCY_PAIR_FRACTION),
                       "efficiency_pairs_minimum": required_count(n, EFFICIENCY_PAIR_FRACTION)},
        "analysis_plan": ANALYSIS_PLAN, "implementation_locks": implementation_locks(),
    })
    atomic_json_dump(value, design_path)
    print(json.dumps({k: value[k] for k in ("stage", "roots", "jobs", "roots_by_set_and_stratum",
                                            "requalification_excluded", "thresholds")} | {
        "design_sha256": file_sha256(design_path), "lean": env["tool_versions"]["lean"]}, indent=2))
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--stage", required=True, choices=("pilot", "formal"))
    freeze(parser.parse_args())
