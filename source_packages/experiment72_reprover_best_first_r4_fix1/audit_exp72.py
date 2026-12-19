"""Independent audit of one analyzed Exp72 stage.

The audit recounts from the raw receipts and proposal files with its own code
and compares with the analysis. It does not import analyze_exp72.py,
experiment72_source.py or the search worker.

- Roots. Every frozen root is a ranked candidate of the frame, in rank order,
  with a qualification receipt that qualifies it and gives its initial keys.
- Receipts. Every receipt belongs to its frozen job, was a single attempt,
  accounts for every tactic it ran, and used no authored step; a new LeanDojo
  session starts only after a tactic timeout.
- Replay. Every search is replayed from its receipt and the proposal files: the
  open nodes are kept in the audit's own priority queue (highest sum of scores,
  then the node created first), the node expanded at each step must be the one
  the queue gives, its proposals must be the file of its text key, the tactics
  run must be the proposals in order without the blocked ones, and every new
  state must be rejected, merged or added exactly as the policy says. The
  counters, the proof and the stop reason must follow.
- Recompilation. The modified file differs from the source only inside the
  declaration and in the appended #print axioms, and the stored Lean output
  gives the recorded verdict.
- Analysis. Policy totals, coverage and savings of text and both against none,
  and the comparison of text with both are recomputed and compared.

Correction fix1 (see experiment72_fix1.py).
- A search that stopped because Lean failed on a tactic (receipt stop reason
  operational_failure_during_tactic) ends its replay at that tactic, which must
  be the last transition of its last expansion.
- Searches that keep no initial state cannot be replayed; they must be
  operational failures, and the recount of the policy totals takes their
  counters from their receipts. They are listed.
- The two supplementary coverage analyses of 2026-11-23 are recounted.
- On a fix1 root the audit checks the frozen locks and the fix1 code locks, and
  that every copied file still has the SHA-256 of the receipt, in the fix1 root
  and in the first root.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import heapq
import json
import math
import re
import statistics
from pathlib import Path
from typing import Any

from experiment72_protocol import (
    ARTIFACT_ROOT, MATHLIB_REPO, PROTOCOL_VERSION, VERSION, assert_sealed, atomic_json_dump, file_sha256, read_json,
    read_jsonl, seal,
)
from experiment72_fix1 import FIX1_ROOT, copies_changed, lock_mode

MERGE_KEY = {"none": None, "text": "text", "both": "both"}
COMPARED = ("text", "both")
BLOCKED_WORDS = re.compile(r"\b(?:sorry|admit)\b")
BLOCKED_PARTS = ("run_tac", "run_cmd", "run_elab", "#eval", "#exit", "IO.Process", "IO.FS", "unsafe")
# A tactic on which Lean itself failed: allowed only as the last transition of a search that stopped for it.
FAILURE_KINDS = ("operational_exception", "unexpected_result")
REPLAYED_COUNTERS = ("expansions", "blocked_proposals", "nodes_created", "cycle_children_rejected", "merged_children",
                     "merged_children_with_other_structure", "merged_children_with_other_raw_text", "lean_rejections",
                     "proofs_given_up", "tactic_timeouts", "successful_nonterminal_transitions")


def canonical_sha(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                          .encode("utf-8")).hexdigest()


def own_both_key(text: str, struct: str) -> str:
    return canonical_sha({"canonicalizer": "exp70_both_v1", "text": text, "struct": struct})


def own_blocked(tactic: str) -> bool:
    return not tactic or bool(BLOCKED_WORDS.search(tactic)) or any(part in tactic for part in BLOCKED_PARTS)


def check_sessions(row: dict[str, Any]) -> list[str]:
    problems = []
    transitions = row.get("transition_rows") or []
    generations = [int(t.get("session_generation", -1)) for t in transitions]
    if transitions and generations[0] != 0:
        problems.append("the first tactic did not run in the first session")
    for before, after, t in zip(generations, generations[1:], transitions):
        if t.get("kind") == "tactic_timeout":
            if after <= before:
                problems.append("a tactic ran in a session after a timeout")
        elif after != before:
            problems.append("a new session started without a timeout")
    restarts = int(row.get("session_restarts", 0))
    if transitions and ((restarts != generations[-1] and row.get("stop_reason") != "session_restart_limit")
                        or restarts < generations[-1]):
        problems.append("the number of restarts is not the number of new sessions")
    if restarts > int(row["job"]["maximum_session_restarts"]) or len(row.get("restart_events") or []) != restarts:
        problems.append("restart count")
    return problems


def replay(row: dict[str, Any], target: dict[str, Any], proposals_dir: Path) -> dict[str, Any]:
    problems = check_sessions(row)
    job, kind = row["job"], MERGE_KEY[row["policy"]]
    root_keys = {"text": row.get("initial_endpoint_key"), "struct": row.get("initial_struct_key"),
                 "both": row.get("initial_both_key")}
    if root_keys["text"] != target["initial_text_key"] or root_keys["struct"] != target["initial_struct_key"] or \
            root_keys["both"] != own_both_key(str(root_keys["text"]), str(root_keys["struct"])):
        problems.append("the initial keys are not those of the qualification")
    root = {"id": 0, "keys": root_keys, "raw": row.get("initial_raw_state_sha256"), "path": [],
            "ancestors": frozenset({root_keys["both"]}), "priority": 0.0}
    heap: list[tuple[float, int]] = [(-0.0, 0)]
    nodes = {0: root}
    created = {k: {root_keys[k]: root} for k in ("text", "struct", "both")}
    count: collections.Counter[str] = collections.Counter(nodes_created=1)
    by_expansion: dict[int, list[dict[str, Any]]] = collections.defaultdict(list)
    for t in row.get("transition_rows") or []:
        by_expansion[int(t["expansion_ordinal"])].append(t)
    proof = None
    expansions = row.get("expansion_rows") or []
    for e in expansions:
        if not heap:
            problems.append("an expansion after the queue was empty")
            break
        _, node_id = heapq.heappop(heap)
        node = nodes[node_id]
        count["expansions"] += 1
        ordinal = count["expansions"]
        if e.get("expansion_ordinal") != ordinal or e.get("node_id") != node_id or e.get("text_key") != node["keys"]["text"] \
                or e.get("struct_key") != node["keys"]["struct"] or e.get("priority") != node["priority"]:
            problems.append(f"expansion {ordinal}: not the node the priority queue gives")
            break
        path = proposals_dir / f"{node['keys']['text']}.json"
        if not path.is_file() or file_sha256(path) != e.get("proposal_file_sha256"):
            problems.append(f"expansion {ordinal}: proposal file missing or changed")
            break
        record = read_json(path)
        assert_sealed(record, f"Exp72 proposals {path.name}")
        if record["text_key"] != node["keys"]["text"] or record["target_id"] != target["target_id"]:
            problems.append(f"expansion {ordinal}: the proposal file belongs to another key")
            break
        expected = [(i, t, s) for i, (t, s) in enumerate(zip(record["tactics"], record["scores"])) if not own_blocked(t)]
        blocked_here = [i for i, t in enumerate(record["tactics"]) if own_blocked(t)]
        rows = by_expansion.get(ordinal, [])
        last_expansion = ordinal == len(expansions)
        # The blocked proposals met before the expansion ended: all of them, unless the search stopped inside it.
        stop_at = len(record["tactics"])
        if last_expansion and rows and rows[-1].get("kind") in ("proof_finished",) + FAILURE_KINDS:
            stop_at = int(rows[-1]["proposal_index"])
        elif last_expansion and len(rows) < len(expected):
            stop_at = expected[len(rows)][0]
        if e.get("blocked_indices") != [i for i in blocked_here if i < stop_at]:
            problems.append(f"expansion {ordinal}: blocked proposals")
        count["blocked_proposals"] += len(e.get("blocked_indices") or [])
        if len(rows) > len(expected) or (len(rows) < len(expected) and not last_expansion):
            problems.append(f"expansion {ordinal}: {len(rows)} tactics run of {len(expected)}")
        for (index, tactic, score), t in zip(expected, rows):
            if t.get("proposal_index") != index or t.get("tactic") != tactic or t.get("score") != score:
                problems.append(f"expansion {ordinal}: proposal {index} is not the tactic run")
                break
            result = t.get("kind")
            if result == "proof_finished":
                proof = node["path"] + [tactic]
                if t is not rows[-1] or not last_expansion:
                    problems.append("tactics ran after the proof")
                break
            if result == "tactic_state":
                count["successful_nonterminal_transitions"] += 1
                keys = {"text": t.get("endpoint_key"), "struct": t.get("struct_key"), "both": t.get("both_key")}
                if None in keys.values() or keys["both"] != own_both_key(str(keys["text"]), str(keys["struct"])):
                    problems.append(f"expansion {ordinal}: inconsistent keys")
                if keys["both"] in node["ancestors"]:
                    expected_child, into = "cycle", None
                elif kind is not None and keys[kind] in created[kind]:
                    expected_child, into = "merged", created[kind][keys[kind]]
                else:
                    expected_child, into = "created", None
                if t.get("child") != expected_child:
                    problems.append(f"expansion {ordinal}: child {t.get('child')} where the policy gives {expected_child}")
                    break
                if expected_child == "cycle":
                    count["cycle_children_rejected"] += 1
                elif expected_child == "merged":
                    count["merged_children"] += 1
                    count["merged_children_with_other_structure"] += into["keys"]["struct"] != keys["struct"]
                    count["merged_children_with_other_raw_text"] += into["raw"] != t.get("raw_state_sha256")
                    if t.get("merged_into_node_id") != into["id"]:
                        problems.append(f"expansion {ordinal}: merged into another node")
                else:
                    child = {"id": count["nodes_created"], "keys": keys, "raw": t.get("raw_state_sha256"),
                             "path": node["path"] + [tactic], "ancestors": node["ancestors"] | {keys["both"]},
                             "priority": node["priority"] + float(score)}
                    if t.get("child_node_id") != child["id"]:
                        problems.append(f"expansion {ordinal}: node numbering")
                    count["nodes_created"] += 1
                    nodes[child["id"]] = child
                    for k in ("text", "struct", "both"):
                        created[k].setdefault(keys[k], child)
                    heapq.heappush(heap, (-child["priority"], child["id"]))
            elif result == "lean_rejection":
                count["lean_rejections"] += 1
            elif result == "proof_given_up":
                count["proofs_given_up"] += 1
            elif result == "tactic_timeout":
                count["tactic_timeouts"] += 1
            elif result in FAILURE_KINDS and t is rows[-1] and last_expansion \
                    and row.get("stop_reason") == "operational_failure_during_tactic" \
                    and row.get("operational_failure") is True:
                count["tactics_where_lean_failed"] += 1
                break
            else:
                problems.append(f"expansion {ordinal}: unexpected result {result}")
        if proof is not None:
            break
    calls = len(row.get("transition_rows") or [])
    reason = row.get("stop_reason")
    if reason == "proved" and proof is None:
        problems.append("the receipt says proved, the replay finds no proof")
    if (proof is not None) != (row.get("solved") is True) or proof != row.get("proof"):
        problems.append("the proof of the receipt is not the path of the replay")
    if reason == "queue_exhausted" and heap:
        problems.append("the queue was not empty")
    if reason == "maximum_tactic_invocations" and calls != job["maximum_tactic_invocations"]:
        problems.append("stopped for the call budget below the budget")
    if reason == "maximum_expansions" and len(expansions) != job["maximum_expansions"]:
        problems.append("stopped for the expansion budget below the budget")
    if calls > job["maximum_tactic_invocations"] or len(expansions) > job["maximum_expansions"]:
        problems.append("a budget was exceeded")
    for name in REPLAYED_COUNTERS:
        if int(row.get(name, 0)) != int(count[name]):
            problems.append(f"{name}: receipt {row.get(name)}, replay {count[name]}")
    return {"counters": dict(count), "problems": problems}


def char_offset(text: str, line: int, column: int) -> int:
    lines = text.split("\n")
    return sum(len(x) + 1 for x in lines[:line - 1]) + column - 1


def independent_render(tactics: list[str]) -> str:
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
        return ["source file changed"]
    modified_path = stage_dir / "recompile/files" / f"{unit['unit_id']}.lean"
    if not modified_path.is_file() or file_sha256(modified_path) != unit.get("modified_file_sha256"):
        return ["modified file missing or changed"]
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


def check_roots(root: Path, stage: str, targets: list[dict[str, Any]]) -> tuple[bool, list[str]]:
    problems = []
    ranked = {r["target_id"]: r for r in read_jsonl(root / "frame/ranked.jsonl")}
    qualification = read_json(root / "qualification/summary.json")
    assert_sealed(qualification, "Exp72 qualification summary")
    left_out = {r["target_id"] for r in qualification["left_out"]}
    ranks = [ranked[t["target_id"]]["rank"] if t["target_id"] in ranked else None for t in targets]
    if None in ranks or ranks != sorted(ranks):
        problems.append("the roots are not ranked candidates in rank order")
    for target in targets:
        row = ranked.get(target["target_id"])
        if row is None:
            continue
        if target["target_id"] in left_out or row["record_sha256"] != target["candidate_record_sha256"]:
            problems.append(f"{target['target_id']}: not the qualified candidate")
        for key in ("file_path", "full_name", "benchmark_start", "benchmark_end", "benchmark_row_sha256"):
            if row[key] != target[key]:
                problems.append(f"{target['target_id']}: {key} differs from the frame")
        path = root / target["qualification_receipt"]
        if not path.is_file() or file_sha256(path) != target["qualification_receipt_sha256"]:
            problems.append(f"{target['target_id']}: qualification receipt missing or changed")
            continue
        receipt = read_json(path)
        assert_sealed(receipt, f"Exp72 qualification {target['target_id']}")
        if receipt.get("qualified") is not True or receipt.get("tactics_executed") != 0 or \
                receipt.get("initial_struct_key") != target["initial_struct_key"] or \
                receipt.get("initial_text_key") != target["initial_text_key"]:
            problems.append(f"{target['target_id']}: the receipt does not qualify the root with these keys")
    return not problems, problems[:20]


def audit(root: Path, stage: str) -> dict[str, Any]:
    stage_dir = root / stage
    design = read_json(stage_dir / "frozen/design.json")
    assert_sealed(design, f"Exp72 {stage} design")
    receipt = lock_mode(root, stage, deep=False)
    analysis = read_json(stage_dir / "analysis/summary.json")
    assert_sealed(analysis, f"Exp72 {stage} analysis")
    target_rows = read_jsonl(stage_dir / "frozen/targets.jsonl")
    targets = {t["target_id"]: t for t in target_rows}
    jobs = read_jsonl(stage_dir / "frozen/jobs.jsonl")
    checks: dict[str, bool] = {
        "design_matches_frozen_files": file_sha256(stage_dir / "frozen/targets.jsonl") == design["targets_sha256"]
                                       and file_sha256(stage_dir / "frozen/jobs.jsonl") == design["jobs_sha256"],
        "analysis_belongs_to_design": analysis.get("design_record_sha256") == design["record_sha256"],
    }
    changed_here = changed_there = []
    if receipt is not None:
        changed_here = copies_changed(root, receipt)
        changed_there = copies_changed(root, receipt, Path(receipt["predecessor_root"]))
        checks.update({
            "analysis_belongs_to_fix1_root": analysis.get("fix1_receipt_sha256") == file_sha256(root / "fix/fix1_receipt.json"),
            "fix1_copies_unchanged": not changed_here,
            "fix1_copies_equal_first_root": not changed_there,
        })
    roots_ok, root_problems = check_roots(root, stage, target_rows)
    checks["roots_are_qualified_ranked_candidates"] = roots_ok
    receipts: dict[tuple[str, str], dict[str, Any]] = {}
    identities = accounting = attempts = True
    for job in jobs:
        row = read_json(stage_dir / "execution/jobs" / f"{job['job_id']}.json")
        assert_sealed(row, f"Exp72 job {job['job_id']}")
        identities = identities and row.get("job") == job and row.get("target_id") == job["target_id"] \
            and row.get("policy") == job["policy"] and job.get("merge_key") == MERGE_KEY[job["policy"]]
        if row.get("operational_failure") is not True:
            accounting = accounting and len(row.get("transition_rows") or []) == row.get("tactic_invocations")
        attempts = attempts and row.get("attempt_ordinal") == 1 and row.get("scientific_retry_count") == 0 \
            and row.get("manual_reconciliation_count") == 0 and row.get("authored_steps_used") is not True
        receipts[(job["target_id"], job["policy"])] = row
    checks.update({"job_identities_exact": identities, "transition_accounting_exact": accounting,
                   "single_attempts_without_retries_or_authored_steps": attempts,
                   "every_root_has_every_policy": len(receipts) == len(targets) * len(MERGE_KEY)})
    replays: dict[tuple[str, str], dict[str, Any]] = {}
    replay_problems: dict[str, list[str]] = {}
    not_replayed = 0
    unreplayed: list[dict[str, Any]] = []
    for (target_id, policy), row in receipts.items():
        if row.get("initial_endpoint_key") is None:
            not_replayed += 1
            unreplayed.append({"job_id": row["job_id"], "target_id": target_id, "policy": policy,
                               "stop_reason": row.get("stop_reason"), "tactic_invocations": row.get("tactic_invocations")})
            if row.get("operational_failure") is not True:
                replay_problems[row["job_id"]] = ["a receipt without an initial state is not an operational failure"]
            continue
        result = replay(row, targets[target_id], stage_dir / "proposals" / target_id)
        replays[(target_id, policy)] = result
        if result["problems"]:
            replay_problems[row["job_id"]] = result["problems"][:8]
    checks["searches_replayed_as_their_policy"] = not replay_problems

    repo = Path(MATHLIB_REPO).expanduser().resolve()
    unit_problems: dict[str, list[str]] = {}
    verified: dict[tuple[str, str], bool] = {}
    for (target_id, policy), row in receipts.items():
        ok = False
        if row.get("solved") is True and row.get("proof"):
            unit_id = canonical_sha(["proof", target_id, list(row["proof"])])[:24]
            path = stage_dir / "recompile/units" / f"{unit_id}.json"
            if not path.is_file():
                unit_problems[unit_id] = ["receipt missing"]
            else:
                unit = read_json(path)
                assert_sealed(unit, f"Exp72 recompile {unit_id}")
                problems = [] if unit.get("tactics") == row["proof"] and unit.get("target_id") == target_id else [
                    "unit does not hold its proof"]
                problems += check_unit(stage_dir, unit, targets[target_id], repo)
                if problems:
                    unit_problems[unit_id] = problems
                ok = unit.get("verified") is True
        verified[(target_id, policy)] = ok
    checks["recompilations_consistent"] = not unit_problems

    reported = {m["policy"]: m for m in analysis["policy_metrics"]}
    metrics_ok = True
    recount = {}
    for policy in MERGE_KEY:
        rows = [(t, receipts[(t, policy)]) for t in targets]
        value = {
            "solved_roots": sum(verified[(t, policy)] for t, _ in rows),
            "search_solved_roots": sum(r.get("solved") is True for _, r in rows),
            "tactic_invocations": sum(int(r.get("tactic_invocations", 0)) for _, r in rows),
            "expansions": sum(int(r.get("expansions", 0)) for _, r in rows),
            "operational_failure_roots": sum(r.get("operational_failure") is True for _, r in rows),
        }
        for name in ("merged_children", "merged_children_with_other_structure", "merged_children_with_other_raw_text",
                     "cycle_children_rejected", "blocked_proposals"):
            # replayed searches from the replay; searches without an initial state (operational failures that
            # cannot be replayed) from their receipts
            value[name] = sum(int(replays[(t, policy)]["counters"].get(name, 0)) if (t, policy) in replays
                              else int(r.get(name, 0)) for t, r in rows)
        recount[policy] = value
        metrics_ok = metrics_ok and all(reported[policy][k] == v for k, v in value.items())
    checks["policy_metrics_reconstructed"] = metrics_ok

    coverage_ok = True
    coverage_recount: dict[str, Any] = {}
    for policy in COMPARED:
        for level in ("verified", "search"):
            losses = gains = denominator = 0
            for target_id in targets:
                base, pol = receipts[(target_id, "none")], receipts[(target_id, policy)]
                complete = base.get("coverage_evaluable") is True and pol.get("coverage_evaluable") is True
                if level == "verified":
                    bs, ps = verified[(target_id, "none")], verified[(target_id, policy)]
                else:
                    bs, ps = base.get("solved") is True, pol.get("solved") is True
                if (not complete) or bs:
                    denominator += 1
                    losses += not (complete and ps)
                gains += complete and ps and not bs
            z = 1.6448536269514722
            upper = None
            if denominator:
                p = losses / denominator
                upper = (p + z * z / (2 * denominator) + z * math.sqrt(
                    p * (1 - p) / denominator + z * z / (4 * denominator * denominator))) / (1 + z * z / denominator)
            reported_cov = analysis["decisions"][policy][level]["coverage"]
            coverage_ok = coverage_ok and reported_cov["losses"] == losses and reported_cov["gains"] == gains and \
                reported_cov["coverage_denominator"] == denominator and (
                    (upper is None and reported_cov["one_sided_95_upper"] is None)
                    or abs(reported_cov["one_sided_95_upper"] - upper) < 1e-12)
            coverage_recount[f"{policy}_{level}"] = {"losses": losses, "gains": gains, "denominator": denominator}
        savings = [int(receipts[(t, "none")].get("tactic_invocations", 0)) - int(receipts[(t, policy)].get(
            "tactic_invocations", 0)) for t in targets if receipts[(t, "none")].get("efficiency_evaluable") is True
            and receipts[(t, policy)].get("efficiency_evaluable") is True]
        mean = statistics.fmean(savings) if savings else None
        reported_mean = analysis["decisions"][policy]["efficiency"]["paired_mean_none_minus_policy_tactic_invocations"]
        coverage_ok = coverage_ok and ((mean is None and reported_mean is None) or
                                       (mean is not None and reported_mean is not None and abs(mean - reported_mean) < 1e-9))
        coverage_recount[f"{policy}_mean_saving"] = mean
    checks["coverage_and_savings_reconstructed"] = coverage_ok

    differ = sum(receipts[(t, "text")].get("coverage_evaluable") is True and receipts[(t, "both")].get(
        "coverage_evaluable") is True and verified[(t, "text")] != verified[(t, "both")] for t in targets)
    checks["text_vs_both_reconstructed"] = analysis["text_vs_both"]["roots_differing_in_solved"] == differ

    # The two supplementary coverage analyses of 2026-11-23, recounted.
    def before_divergence(target_id: str) -> bool:
        three = [receipts[(target_id, p)] for p in MERGE_KEY]
        return (all(r.get("operational_failure") is True for r in three)
                and len({int(r.get("tactic_invocations", 0)) for r in three}) == 1
                and all(int(r.get("expansions", 0)) <= 1 for r in three))

    sup = analysis.get("supplementary_post_hoc") or {}
    excluded = {t for t in targets if before_divergence(t)}
    sup_ok = set(sup.get("roots_excluded_before_divergence", [None])) == excluded
    sup_recount: dict[str, Any] = {"excluded_before_divergence": len(excluded)}
    for policy in COMPARED:
        for level in ("verified", "search"):
            s1_losses = s1_denominator = s2_losses = s2_denominator = 0
            for target_id in targets:
                base, pol = receipts[(target_id, "none")], receipts[(target_id, policy)]
                complete = base.get("coverage_evaluable") is True and pol.get("coverage_evaluable") is True
                if level == "verified":
                    bs, ps = verified[(target_id, "none")], verified[(target_id, policy)]
                else:
                    bs, ps = base.get("solved") is True, pol.get("solved") is True
                if target_id not in excluded and ((not complete) or bs):
                    s1_denominator += 1
                    s1_losses += not (complete and ps)
                if base.get("coverage_evaluable") is True and bs:
                    s2_denominator += 1
                    s2_losses += not (pol.get("coverage_evaluable") is True and ps)
            reported = (sup.get(policy) or {}).get(level) or {}
            r1 = reported.get("excluding_failures_before_divergence") or {}
            r2 = reported.get("losses_only_where_none_completed_and_solved") or {}
            sup_ok = sup_ok and r1.get("losses") == s1_losses and r1.get("coverage_denominator") == s1_denominator \
                and r2.get("losses") == s2_losses and r2.get("coverage_denominator") == s2_denominator
            sup_recount[f"{policy}_{level}"] = {"excluding_failures_before_divergence": [s1_losses, s1_denominator],
                                                "losses_only_where_none_completed_and_solved": [s2_losses, s2_denominator]}
    checks["supplementary_reconstructed"] = sup_ok

    passed = all(checks.values())
    value = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage,
        "analysis_record_sha256": analysis["record_sha256"], "checks": checks, "root_problems": root_problems,
        "searches_replayed": len(replays), "searches_not_replayed_operational_failures": not_replayed,
        "searches_not_replayed": unreplayed, "reconstructed_supplementary": sup_recount,
        "fix1_copies_changed": changed_here[:20], "fix1_copies_differing_from_first_root": changed_there[:20],
        "replay_problems": replay_problems, "recompilation_problems": unit_problems,
        "reconstructed_policy_metrics": recount, "reconstructed_coverage": coverage_recount,
        "audit_passed": passed, "next_step": "Export." if passed else "STOP; the audit failed.",
    })
    atomic_json_dump(value, stage_dir / "audit/summary.json")
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(FIX1_ROOT if FIX1_ROOT.exists() else ARTIFACT_ROOT))
    parser.add_argument("--stage", required=True, choices=("pilot", "formal"))
    args = parser.parse_args()
    result = audit(Path(args.artifact_root).resolve(), args.stage)
    print(json.dumps({k: result[k] for k in ("stage", "checks", "root_problems", "searches_replayed", "replay_problems",
                                             "searches_not_replayed", "reconstructed_supplementary",
                                             "fix1_copies_changed", "fix1_copies_differing_from_first_root",
                                             "recompilation_problems", "audit_passed", "next_step")},
                     indent=2, ensure_ascii=False))
