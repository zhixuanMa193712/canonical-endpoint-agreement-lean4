"""Freeze the Exp72 pilot or formal stage before any of its searches runs.

The freeze refuses unless the frame and the qualification are complete and
unchanged, the Exp70 REPL build is the recorded one, the model folder holds the
files of Exp67, the generator Python exists, and, for the formal stage, the
pilot passed its gate. It records the environment, the roots, one job per root
and policy in the root's frozen cyclic order, the budgets, the generator
settings, the seeds, the thresholds, the analysis plan and the SHA-256 of every
package file. An existing design is never overwritten.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
from pathlib import Path
from typing import Any

from experiment72_protocol import (
    ARTIFACT_ROOT, BENCHMARK_SHA256, BOOTSTRAP_REPLICATES, BOOTSTRAP_SEED, COVERAGE_NONINFERIORITY_MARGIN,
    EFFICIENCY_PAIR_FRACTION, GENERATOR, GENERATOR_BACKEND, GENERATOR_PYTHON, INFORMATION_MINIMUM_MULTISTEP_SOLVES,
    LEAN_DOJO_VERSION, LEAN_VERSION_MARK, MATHLIB_REPO, MAX_EXPANSIONS, MAX_SESSION_RESTARTS, MAX_TACTIC_INVOCATIONS,
    MODEL_DIR, POLICIES, POLICY_KEY, POLICY_ORDER_SEED, POLICY_TIMEOUT_SECONDS, PRIMARY_POLICY, PROTOCOL_VERSION,
    RECOMPILE_TIMEOUT_SECONDS, REPO_COMMIT, ROOTS, SAMPLE_SEED, TACTIC_TIMEOUT_SECONDS, TOOLCHAIN, VERSION,
    assert_sealed, atomic_json_dump, atomic_jsonl_dump, file_sha256, implementation_locks, json_sha256,
    model_files, policy_order, read_json, read_jsonl, repl_paths, required_count, seal, validate_repl,
)

ANALYSIS_PLAN = {
    "unit": "theorem root; the three policies are paired within a root",
    "question": "in best-first search driven by ReProver's proposals and without any authored step, does merging "
                "new states with a node of equal text and equal structure lose proofs that the search without "
                "merging finds, and how many tactic calls does it save",
    "primary": "both against none",
    "solved": "a policy solves a root when the search found a proof and that proof recompiles in its source file "
              "with no error, no sorry, and #print axioms without sorryAx; search-level solves are reported too",
    "information_gate": f"none solves at least {INFORMATION_MINIMUM_MULTISTEP_SOLVES} roots with a proof of two "
                        "or more steps",
    "coverage": "the roots that none solves, together with the roots where either search failed operationally; "
                "a loss is such a root that both does not solve (an incomplete pair is a loss); one-sided 95% Wilson "
                "upper bound of the loss fraction against the margin 0.05",
    "efficiency": "paired actual tactic invocations, none minus both, over complete pairs; at least "
                  "ceil(n * 60 / 64) pairs and a positive one-sided 95% lower bound (normal approximation); "
                  "95% bootstrap interval of the mean over roots, 20,000 times",
    "decision": "integrity, information gate, coverage noninferiority, efficiency, in this order",
    "descriptive": "text against none and against both, root by root; gains of both over none; expansions, calls "
                   "to the first proof at roots solved by both policies, merged children and how many of them differ "
                   "from the kept node in structure or in printed text, proposal files generated and reused, "
                   "generation time, Lean time and wall clock",
    "theorem_scope": "Theorem 1 covers breadth-first search; best-first search is reported as empirical evidence",
    "timeouts": "after a tactic timeout the session is reopened and the path replayed before the next tactic; "
                "replayed tactics are not charged to the budget and the time is not charged to the policy clock",
    "pilot_gate": "pilot_go when the integrity checks pass, no pilot job failed operationally, and every expansion "
                  "of every pilot search used the proposal file of its text key unchanged",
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
    from experiment72_dojo import canonical_repo, check_lean_dojo_api, environment_receipt, load_lean_dojo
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
        raise FileExistsError(f"Exp72 {stage} already frozen: {design_path}")
    frame = read_json(root / "frame/receipt.json")
    assert_sealed(frame, "Exp72 frame receipt")
    qualification = read_json(root / "qualification/summary.json")
    assert_sealed(qualification, "Exp72 qualification summary")
    targets_path = root / f"qualification/targets_{stage}.jsonl"
    if file_sha256(targets_path) != qualification[f"targets_{stage}_sha256"]:
        raise ValueError("Exp72 qualified targets changed")
    repl = validate_repl()
    model = model_files(MODEL_DIR)
    if model["files_sha256"] != GENERATOR["files_sha256"]:
        raise ValueError(f"the model folder {MODEL_DIR} does not hold the files of Exp67")
    if not Path(GENERATOR_PYTHON).is_file():
        raise FileNotFoundError(f"the generator Python {GENERATOR_PYTHON} does not exist (set EXP72_GENERATOR_PYTHON)")
    pilot_summary_sha = None
    if stage == "formal":
        pilot = read_json(root / "pilot/analysis/summary.json")
        assert_sealed(pilot, "Exp72 pilot analysis")
        if pilot.get("pilot_go") is not True:
            raise ValueError("the Exp72 pilot did not pass its gate")
        pilot_summary_sha = file_sha256(root / "pilot/analysis/summary.json")
    targets = read_jsonl(targets_path)
    if len(targets) != ROOTS[stage]:
        raise ValueError(f"{len(targets)} Exp72 {stage} roots, expected {ROOTS[stage]}")
    for target in targets:
        assert_sealed(target, f"Exp72 target {target['target_id']}")
    env = environment()
    if repl["lean_version"] != env["tool_versions"]["lean"]:
        raise ValueError("the Exp70 REPL was built with another Lean than the one of the checkout")
    jobs = []
    for target in targets:
        order = policy_order(target["target_id"])
        for position, policy in enumerate(order, start=1):
            job = {
                "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage,
                "target_id": target["target_id"], "theorem_id": target["theorem_id"], "policy": policy,
                "merge_key": POLICY_KEY.get(policy), "policy_execution_position": position, "policy_order": order,
                "job_id": json_sha256([PROTOCOL_VERSION, stage, target["target_id"], policy])[:24],
                "maximum_tactic_invocations": MAX_TACTIC_INVOCATIONS, "maximum_expansions": MAX_EXPANSIONS,
                "policy_timeout_seconds": POLICY_TIMEOUT_SECONDS, "tactic_timeout_seconds": TACTIC_TIMEOUT_SECONDS,
                "maximum_session_restarts": MAX_SESSION_RESTARTS, "ancestor_rejection_key": "both",
                "authored_steps_used": False, "scientific_retry_permitted": False,
            }
            job["job_identity_sha256"] = json_sha256(job)
            jobs.append(job)
    atomic_jsonl_dump(targets, root / stage / "frozen/targets.jsonl")
    atomic_jsonl_dump(jobs, root / stage / "frozen/jobs.jsonl")
    n = len(targets)
    value = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage,
        "frozen_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "environment": env, "benchmark_sha256": BENCHMARK_SHA256, "sample_seed": SAMPLE_SEED,
        "frame_receipt_sha256": file_sha256(root / "frame/receipt.json"),
        "qualification_summary_sha256": file_sha256(root / "qualification/summary.json"),
        "repl_receipt_sha256": file_sha256(repl_paths()["receipt"]), "repl_root": str(repl_paths()["base"]),
        "repl_lean_version": repl["lean_version"],
        "model_dir": str(MODEL_DIR), "model_files_sha256": model["files_sha256"], "generator": GENERATOR,
        "generator_backend": GENERATOR_BACKEND, "generator_python": str(GENERATOR_PYTHON),
        "pilot_analysis_sha256": pilot_summary_sha,
        "roots": n, "root_order": [t["target_id"] for t in targets],
        "targets_sha256": file_sha256(root / stage / "frozen/targets.jsonl"),
        "jobs": len(jobs), "jobs_sha256": file_sha256(root / stage / "frozen/jobs.jsonl"),
        "policies": list(POLICIES), "policy_keys": POLICY_KEY, "primary_policy": PRIMARY_POLICY,
        "policy_execution": "one job at a time; the three policies of a root in its frozen cyclic order; no retries; "
                            "proposals cached per root and text key and shared by the policies",
        "budgets": {"maximum_tactic_invocations": MAX_TACTIC_INVOCATIONS, "maximum_expansions": MAX_EXPANSIONS,
                    "policy_timeout_seconds": POLICY_TIMEOUT_SECONDS, "tactic_timeout_seconds": TACTIC_TIMEOUT_SECONDS,
                    "maximum_session_restarts": MAX_SESSION_RESTARTS,
                    "recompile_timeout_seconds": RECOMPILE_TIMEOUT_SECONDS},
        "seeds": {"sample": SAMPLE_SEED, "policy_order": POLICY_ORDER_SEED, "bootstrap": BOOTSTRAP_SEED,
                  "bootstrap_replicates": BOOTSTRAP_REPLICATES},
        "thresholds": {"noninferiority_margin": COVERAGE_NONINFERIORITY_MARGIN,
                       "information_minimum_multistep_solves": INFORMATION_MINIMUM_MULTISTEP_SOLVES,
                       "efficiency_pair_fraction": list(EFFICIENCY_PAIR_FRACTION),
                       "efficiency_pairs_minimum": required_count(n, EFFICIENCY_PAIR_FRACTION)},
        "analysis_plan": ANALYSIS_PLAN, "implementation_locks": implementation_locks(),
    })
    atomic_json_dump(value, design_path)
    print(json.dumps({k: value[k] for k in ("stage", "roots", "jobs", "thresholds")} | {
        "design_sha256": file_sha256(design_path), "lean": env["tool_versions"]["lean"]}, indent=2))
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--stage", required=True, choices=("pilot", "formal"))
    freeze(parser.parse_args())
