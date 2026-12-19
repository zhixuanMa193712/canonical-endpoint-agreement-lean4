"""Independent audit of one analyzed Exp68 stage.

The audit recounts from the raw receipts with its own code and compares with
the analysis: every receipt and its frozen job, the tactic accounting, every
recompilation (the modified file differs from the source only inside the
declaration and in the appended #print axioms, the stored Lean output gives
the recorded verdict), the policy totals, the coverage losses of both pruning
policies at both levels, the paired savings, the random-representative
differences and the reproduction of the Exp62 receipts. It does not import
analyze_exp68.py or experiment68_source.py.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import statistics
import zipfile
from pathlib import Path
from typing import Any

from experiment68_protocol import (
    ARTIFACT_ROOT, EXP62, EXP62_POLICIES, MATHLIB_REPO, POLICIES, PROTOCOL_VERSION, PRUNING_POLICIES, VERSION,
    assert_sealed, atomic_json_dump, file_sha256, find_archive, read_json, read_jsonl, seal,
    validate_implementation_locks,
)


def canonical_sha(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                          .encode("utf-8")).hexdigest()


def char_offset(text: str, line: int, column: int) -> int:
    lines = text.split("\n")
    return sum(len(x) + 1 for x in lines[:line - 1]) + column - 1


def independent_render(tactics: list[str]) -> str:
    """The documented rule: one tactic per line, two spaces; later lines of a tactic keep their indentation."""
    out = []
    for tactic in tactics:
        first, *rest = tactic.replace("\r\n", "\n").split("\n")
        out.append("  " + first.strip())
        out += [("  " + x.rstrip()) if x.strip() else "" for x in rest]
    return "\n".join(out)


def independent_verdict(returncode: Any, output: str, private: bool) -> bool:
    lines = output.splitlines()
    if returncode != 0 or any(x.startswith("error:") or ": error" in x for x in lines):
        return False
    if any("declaration uses 'sorry'" in x for x in lines):
        return False
    if private:
        return True
    if "sorryAx" in output:
        return False
    return any("depends on axioms" in x or "does not depend on any axioms" in x for x in lines)


def check_unit(stage_dir: Path, unit: dict[str, Any], target: dict[str, Any], repo: Path) -> list[str]:
    problems = []
    if unit.get("status") == "proof_location_failed":
        return [] if unit.get("verified") is False else ["a location failure counted as verified"]
    source_path = repo / target["file_path"]
    if not source_path.is_file() or file_sha256(source_path) != unit.get("source_sha256"):
        problems.append("source file changed")
        return problems
    modified_path = stage_dir / "recompile/files" / f"{unit['unit_id']}.lean"
    if not modified_path.is_file() or file_sha256(modified_path) != unit.get("modified_file_sha256"):
        return problems + ["modified file missing or changed"]
    source = source_path.read_text(encoding="utf-8")
    modified = modified_path.read_text(encoding="utf-8")
    begin = char_offset(source, *target["benchmark_start"])
    finish = char_offset(source, *target["benchmark_end"])
    head, tail = source[:begin], source[finish:]
    if not modified.startswith(head):
        problems.append("text before the declaration changed")
    body = modified[len(head):]
    tail_core = tail.rstrip("\n")
    appended = re.search(r"\n\n#print axioms [^\n]+\n$", body)
    core = body[:appended.start()] if appended else body
    if tail_core and not core.endswith(tail_core):
        problems.append("text after the declaration changed")
    declaration = core[:len(core) - len(tail_core)] if tail_core else core
    if not declaration.endswith(":= by\n" + independent_render(unit["tactics"])):
        problems.append("the written proof is not the unit's tactics")
    private = target["full_name"].startswith("_private.")
    if not private and not appended:
        problems.append("#print axioms missing")
    if unit.get("status") in ("compiled", "timeout"):
        store = stage_dir / "recompile/outputs" / f"{unit['output_sha256']}.txt"
        if not store.is_file():
            problems.append("stored Lean output missing")
        else:
            output = store.read_text(encoding="utf-8")
            if canonical_sha(output) != unit["output_sha256"]:
                problems.append("stored Lean output changed")
            expected = independent_verdict(unit.get("returncode"), output, private) and not unit.get("timed_out")
            if expected != (unit.get("verified") is True):
                problems.append(f"verdict differs: audit {expected}, receipt {unit.get('verified')}")
    return problems


def audit(root: Path, stage: str, exp62_results: str | None) -> dict[str, Any]:
    stage_dir = root / stage
    design = read_json(stage_dir / "frozen/design.json")
    assert_sealed(design, f"Exp68 {stage} design")
    validate_implementation_locks(design["implementation_locks"])
    analysis = read_json(stage_dir / "analysis/summary.json")
    assert_sealed(analysis, f"Exp68 {stage} analysis")
    targets = {t["target_id"]: t for t in read_jsonl(stage_dir / "frozen/targets.jsonl")}
    jobs = read_jsonl(stage_dir / "frozen/jobs.jsonl")
    checks: dict[str, bool] = {
        "design_matches_frozen_files": file_sha256(stage_dir / "frozen/targets.jsonl") == design["targets_sha256"]
                                       and file_sha256(stage_dir / "frozen/jobs.jsonl") == design["jobs_sha256"],
        "analysis_belongs_to_design": analysis.get("design_record_sha256") == design["record_sha256"],
    }
    receipts: dict[tuple[str, str], dict[str, Any]] = {}
    identities = accounting = attempts = True
    for job in jobs:
        row = read_json(stage_dir / "execution/jobs" / f"{job['job_id']}.json")
        assert_sealed(row, f"Exp68 job {job['job_id']}")
        identities = identities and row.get("job") == job and row.get("target_id") == job["target_id"] \
            and row.get("policy") == job["policy"]
        if row.get("operational_failure") is not True:
            accounting = accounting and len(row.get("transition_rows") or []) == row.get("tactic_invocations")
            accounting = accounting and all(t.get("tactic") in targets[job["target_id"]]["candidate_panel"]
                                            for t in row.get("transition_rows") or [])
        attempts = attempts and row.get("attempt_ordinal") == 1 and row.get("scientific_retry_count") == 0 \
            and row.get("manual_reconciliation_count") == 0
        receipts[(job["target_id"], job["policy"])] = row
    checks.update({"job_identities_exact": identities, "transition_accounting_exact": accounting,
                   "single_attempts_without_retries": attempts,
                   "every_root_has_every_policy": len(receipts) == len(targets) * len(POLICIES)})

    repo = Path(MATHLIB_REPO).expanduser().resolve()
    unit_cache: dict[str, dict[str, Any]] = {}
    unit_problems: dict[str, list[str]] = {}

    def unit_for(unit_id: str, target: dict[str, Any], tactics: list[str], kind: str) -> dict[str, Any] | None:
        if unit_id in unit_cache:
            return unit_cache[unit_id]
        path = stage_dir / "recompile/units" / f"{unit_id}.json"
        if not path.is_file():
            unit_problems[unit_id] = ["receipt missing"]
            unit_cache[unit_id] = None  # type: ignore[assignment]
            return None
        unit = read_json(path)
        assert_sealed(unit, f"Exp68 recompile {unit_id}")
        problems = []
        if unit.get("target_id") != target["target_id"] or unit.get("kind") != kind or unit.get("tactics") != tactics:
            problems.append("unit does not hold its proof")
        problems += check_unit(stage_dir, unit, target, repo)
        if problems:
            unit_problems[unit_id] = problems
        unit_cache[unit_id] = unit
        return unit

    verified: dict[tuple[str, str], bool] = {}
    control_ok: dict[str, bool] = {}
    for target_id, target in targets.items():
        unit = unit_for(canonical_sha(["control", target_id])[:24], target, list(target["authored_witness_tactics"]),
                        "authored_control")
        control_ok[target_id] = unit is not None and unit.get("verified") is True
    for (target_id, policy), row in receipts.items():
        ok = False
        if row.get("solved") is True and row.get("proof"):
            unit = unit_for(canonical_sha(["proof", target_id, list(row["proof"])])[:24], targets[target_id],
                            list(row["proof"]), "search_proof")
            ok = unit is not None and unit.get("verified") is True
        verified[(target_id, policy)] = ok
    checks["recompilations_consistent"] = not unit_problems

    reported = {m["policy"]: m for m in analysis["policy_metrics"]}
    metrics_ok = True
    recount = {}
    for policy in POLICIES:
        rows = [(t, receipts[(t, policy)]) for t in targets]
        value = {
            "solved_roots": sum(verified[(t, policy)] for t, _ in rows),
            "search_solved_roots": sum(r.get("solved") is True for _, r in rows),
            "multistep_solved_roots": sum(verified[(t, policy)] and (r.get("proof_length") or 0) >= 2 for t, r in rows),
            "tactic_invocations": sum(int(r.get("tactic_invocations", 0)) for _, r in rows),
            "expanded_nodes": sum(int(r.get("expanded_nodes", 0)) for _, r in rows),
            "operational_failure_roots": sum(r.get("operational_failure") is True for _, r in rows),
        }
        recount[policy] = value
        metrics_ok = metrics_ok and all(reported[policy][k] == v for k, v in value.items())
    checks["policy_metrics_reconstructed"] = metrics_ok

    coverage_ok = True
    coverage_recount = {}
    n = len(targets)
    for policy in PRUNING_POLICIES:
        for level in ("verified", "search"):
            losses = 0
            for target_id in targets:
                full, pol = receipts[(target_id, "full")], receipts[(target_id, policy)]
                complete = full.get("coverage_evaluable") is True and pol.get("coverage_evaluable") is True
                if level == "verified":
                    complete = complete and control_ok[target_id]
                    fs, ps = verified[(target_id, "full")], verified[(target_id, policy)]
                else:
                    fs, ps = full.get("solved") is True, pol.get("solved") is True
                losses += (not complete) or (fs and not ps)
            z = 1.6448536269514722
            p = losses / n
            upper = (p + z * z / (2 * n) + z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / (1 + z * z / n)
            reported_cov = analysis["decisions"][policy][level]["coverage"]
            coverage_ok = coverage_ok and reported_cov["losses"] == losses and \
                abs(reported_cov["one_sided_95_upper"] - upper) < 1e-12
            coverage_recount[f"{policy}_{level}"] = {"losses": losses, "one_sided_95_upper": upper}
        savings = [int(receipts[(t, "full")].get("tactic_invocations", 0)) - int(receipts[(t, policy)].get(
            "tactic_invocations", 0)) for t in targets if receipts[(t, "full")].get("efficiency_evaluable") is True
            and receipts[(t, policy)].get("efficiency_evaluable") is True]
        mean = statistics.fmean(savings) if savings else None
        reported_mean = analysis["decisions"][policy]["efficiency"]["paired_mean_full_minus_policy_tactic_invocations"]
        coverage_ok = coverage_ok and ((mean is None and reported_mean is None) or
                                       (mean is not None and reported_mean is not None and abs(mean - reported_mean) < 1e-9))
        coverage_recount[f"{policy}_mean_saving"] = mean
    checks["coverage_and_savings_reconstructed"] = coverage_ok

    differing = 0
    for target_id in targets:
        rr, ea = receipts[(target_id, "random_representative")], receipts[(target_id, "effect_aware")]
        complete = rr.get("coverage_evaluable") is True and ea.get("coverage_evaluable") is True
        differing += complete and (
            verified[(target_id, "random_representative")] != verified[(target_id, "effect_aware")]
            or (rr.get("solved") is True) != (ea.get("solved") is True)
            or rr.get("tactic_invocations") != ea.get("tactic_invocations"))
    checks["random_representative_differences_reconstructed"] = (
        differing == analysis["random_representative_vs_effect_aware"]["differing_roots"])

    archive = find_archive(EXP62["results_name"], exp62_results)
    agreement = {f: 0 for f in ("solved", "proof", "tactic_invocations", "expanded_nodes", "stop_reason")}
    comparisons = 0
    with zipfile.ZipFile(archive) as z:
        names = set(z.namelist())
        index = {}
        for phase in ("pilot", "confirmation"):
            member = f"{EXP62['prefix']}{phase}/frozen/jobs.jsonl"
            if member in names:
                for line in z.read(member).decode("utf-8").splitlines():
                    if line.strip():
                        job = json.loads(line)
                        index[(job["target_id"], job["policy"])] = f"{EXP62['prefix']}{phase}/execution/jobs/{job['job_id']}.json"
        for target_id in targets:
            for policy in EXP62_POLICIES:
                if (target_id, policy) not in index:
                    continue
                old = json.loads(z.read(index[(target_id, policy)]).decode("utf-8"))
                new = receipts[(target_id, policy)]
                comparisons += 1
                for field in agreement:
                    agreement[field] += (old.get(field) == new.get(field))
    reported_repro = analysis["reproduction_of_exp62"]
    checks["reproduction_counts_reconstructed"] = (
        comparisons == reported_repro["comparisons"]
        and all(agreement[f] == reported_repro["agreement"][f] for f in agreement))

    passed = all(checks.values())
    value = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage,
        "analysis_record_sha256": analysis["record_sha256"], "checks": checks,
        "recompilation_problems": unit_problems, "reconstructed_policy_metrics": recount,
        "reconstructed_coverage": coverage_recount, "reconstructed_random_representative_differences": differing,
        "reconstructed_reproduction": {"comparisons": comparisons, "agreement": agreement},
        "audit_passed": passed,
        "next_step": "Export." if passed else "STOP; the audit failed.",
    })
    atomic_json_dump(value, stage_dir / "audit/summary.json")
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--stage", required=True, choices=("pilot", "formal"))
    parser.add_argument("--exp62-results")
    args = parser.parse_args()
    result = audit(Path(args.artifact_root).resolve(), args.stage, args.exp62_results)
    print(json.dumps({k: result[k] for k in ("stage", "checks", "recompilation_problems", "audit_passed",
                                             "next_step")}, indent=2, ensure_ascii=False))
