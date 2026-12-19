"""Independent audit of one analyzed Exp70 stage.

The audit recounts from the raw receipts with its own code and compares with
the analysis. It does not import analyze_exp70.py, experiment70_source.py or
the selection functions of experiment70_protocol.py.

- Roots. The frozen targets are the targets of the Exp68 archive, in the same
  order.
- Receipts. Every receipt belongs to its frozen job, was a single attempt, and
  accounts for every tactic it ran.
- Replay. Every search is replayed from its executed tactics alone: the queue
  is rebuilt with the audit's own statement of the policy, and at every
  expanded node the recorded parent, the order of the candidates and the three
  keys must be what the replay expects. The counters of the receipt (kept,
  dropped and rejected children, duplicates under each key, split groups), its
  proof and its stop reason must follow.
- Recompilation. The modified file differs from the source only inside the
  declaration and in the appended #print axioms, and the stored Lean output
  gives the recorded verdict.
- Analysis. The policy totals, the losses and savings of the five pruning
  policies at both levels, the comparison of the both key with the text key,
  the duplicate statistics and the reproduction of the Exp68 receipts are
  recomputed and compared.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import math
import re
import statistics
import zipfile
from pathlib import Path
from typing import Any

from experiment70_protocol import (
    ARTIFACT_ROOT, EXP68, MATHLIB_REPO, PROTOCOL_VERSION, VERSION, assert_sealed, atomic_json_dump, file_sha256,
    find_archive, read_json, read_jsonl, seal, validate_implementation_locks,
)

# The audit's own statement of the six policies: where duplicates are looked for, and by which key.
RULES = {
    "full": (None, None),
    "sibling_text": ("node", "text"),
    "sibling_both": ("node", "both"),
    "sibling_struct": ("node", "struct"),
    "global_text": ("search", "text"),
    "global_both": ("search", "both"),
}
PRUNING = tuple(name for name in RULES if name != "full")
REPEATS_EXP68 = {"full": "full", "sibling_text": "effect_aware", "global_text": "global_merge"}
COMPARED = (("sibling_both", "sibling_text"), ("global_both", "global_text"))
KEY_NAMES = ("text", "struct", "both")
WITNESS_RANK = 3  # the registered next step is the fourth candidate
REPLAYED_COUNTERS = (
    "expanded_nodes", "successful_nonterminal_transitions", "lean_rejections", "tactic_timeouts", "selected_children",
    "cycle_children_rejected", "witness_injections", "maximum_queue_size", "sibling_duplicates_text",
    "sibling_duplicates_struct", "sibling_duplicates_both", "text_groups_split_by_structure",
    "structure_groups_split_by_text", "dropped_children", "dropped_children_differing_in_other_key",
    "global_duplicates_dropped", "struct_key_unavailable",
)
DUPLICATE_COUNTERS = ("sibling_duplicates_text", "sibling_duplicates_struct", "sibling_duplicates_both",
                      "text_groups_split_by_structure", "structure_groups_split_by_text")
REPRODUCED = ("solved", "proof", "tactic_invocations", "expanded_nodes", "stop_reason", "transitions",
              "endpoint_keys")


def canonical_sha(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                          .encode("utf-8")).hexdigest()


def own_both_key(text: str, struct: str) -> str:
    return canonical_sha({"canonicalizer": "exp70_both_v1", "text": text, "struct": struct})


def own_candidate_order(panel: list[str], witness: str | None) -> list[str]:
    """The panel, with the registered next step of the node moved to rank four."""
    if witness is None or witness not in panel:
        return list(panel)
    at = panel.index(witness)
    rest = panel[:at] + panel[at + 1:]
    rank = min(WITNESS_RANK, len(rest))
    return rest[:rank] + [witness] + rest[rank:]


def replay(row: dict[str, Any], target: dict[str, Any]) -> dict[str, Any]:
    """Rebuild one search from its executed tactics; return the recomputed counters and what does not fit."""
    problems: list[str] = []
    scope, kind = RULES[row["policy"]]
    job = row["job"]
    panel = list(target["candidate_panel"])
    witness_of = target["live_witness_next_tactic_by_endpoint"]
    transitions = row.get("transition_rows") or []
    groups: dict[int, list[dict[str, Any]]] = {}
    for t in transitions:
        groups.setdefault(int(t["expanded_node_ordinal"]), []).append(t)
    ordinals = [int(t["expanded_node_ordinal"]) for t in transitions]
    if ordinals != sorted(ordinals) or sorted(groups) != list(range(1, len(groups) + 1)):
        problems.append("the executed tactics are not grouped by consecutive expanded nodes")
    root = {"text": row.get("initial_endpoint_key"), "struct": row.get("initial_struct_key"),
            "both": row.get("initial_both_key")}
    if root["text"] != target["live_initial_endpoint_key"]:
        problems.append("the initial text key is not the one recorded for the root")
    if root["both"] != own_both_key(str(root["text"]), str(root["struct"])):
        problems.append("the initial both key is not text and structure")
    queue: collections.deque[tuple[dict[str, Any], list[str], frozenset[str]]] = collections.deque(
        [(root, [], frozenset({root["text"]}))])
    kept = {k: {root[k]: root} for k in KEY_NAMES}      # keys kept anywhere in the search, with their node
    observed = {k: {root[k]} for k in KEY_NAMES}
    count: collections.Counter[str] = collections.Counter(maximum_queue_size=1)
    count["struct_key_unavailable"] = int(str(root["struct"]).startswith("unavailable:"))
    expanded, proof, end = 0, None, None
    while queue:
        if expanded >= job["maximum_expanded_nodes"]:
            end = "maximum_expanded_nodes"
            break
        if expanded == len(groups) and row.get("stop_reason") == "policy_timeout" and row.get("expanded_nodes") == expanded:
            end = "policy_timeout"  # the clock was read before the next node was taken from the queue
            break
        keys, path, ancestors = queue.popleft()
        if len(path) >= job["maximum_search_depth"]:
            continue
        expanded += 1
        witness = witness_of.get(keys["text"])
        count["witness_injections"] += witness is not None
        expected = own_candidate_order(panel, witness)
        group = groups.get(expanded, [])
        children: list[tuple[str, dict[str, Any]]] = []
        stopped = None
        for position, t in enumerate(group):
            if position >= len(expected) or t.get("tactic") != expected[position] \
                    or t.get("candidate_position_executed") != position:
                problems.append(f"node {expanded}: candidate {position} is not the expected tactic")
            if t.get("parent_endpoint_key") != keys["text"] or t.get("parent_struct_key") != keys["struct"] \
                    or t.get("parent_depth") != len(path):
                problems.append(f"node {expanded}: the policy would not have expanded this node here")
            if t.get("registered_next_witness") != (t.get("tactic") == witness):
                problems.append(f"node {expanded}: witness flag")
            result = t.get("kind")
            if result == "proof_finished":
                proof, stopped = path + [t["tactic"]], "proved"
            elif result == "tactic_state":
                count["successful_nonterminal_transitions"] += 1
                child = {"text": t.get("endpoint_key"), "struct": t.get("struct_key"), "both": t.get("both_key")}
                if None in child.values() or child["both"] != own_both_key(str(child["text"]), str(child["struct"])):
                    problems.append(f"node {expanded}: the keys of a new state are incomplete or inconsistent")
                count["struct_key_unavailable"] += str(child["struct"]).startswith("unavailable:")
                for k in KEY_NAMES:
                    observed[k].add(child[k])
                children.append((t["tactic"], child))
            elif result == "lean_rejection":
                count["lean_rejections"] += 1
            elif result == "tactic_timeout":
                count["tactic_timeouts"] += 1
            else:
                stopped = "operational_failure_during_tactic"
            if stopped is not None:
                if position != len(group) - 1:
                    problems.append(f"node {expanded}: tactics ran after the search had stopped")
                break
        if stopped is not None:
            end = stopped
            break
        if len(group) < len(expected):
            end = "budget_inside_node"  # a budget ended the search before every candidate of the node had run
            break
        # Duplicates among the children of this node, under each key.
        for k in KEY_NAMES:
            count[f"sibling_duplicates_{k}"] += len(children) - len({child[k] for _, child in children})
        structures_of_text: dict[str, set[str]] = collections.defaultdict(set)
        texts_of_structure: dict[str, set[str]] = collections.defaultdict(set)
        for _, child in children:
            structures_of_text[child["text"]].add(child["struct"])
            texts_of_structure[child["struct"]].add(child["text"])
        count["text_groups_split_by_structure"] += sum(len(v) > 1 for v in structures_of_text.values())
        count["structure_groups_split_by_text"] += sum(len(v) > 1 for v in texts_of_structure.values())
        # The children the policy keeps.
        if kind is None:
            keep = list(range(len(children)))
        else:
            first_here: dict[str, int] = {}
            keep = []
            for index, (_, child) in enumerate(children):
                if scope == "search" and child[kind] in kept[kind]:
                    continue  # this key was kept earlier, somewhere in the search
                if child[kind] in first_here:
                    continue  # an earlier child of this node has this key
                first_here[child[kind]] = index
                keep.append(index)
            dropped = [index for index in range(len(children)) if index not in keep]
            count["dropped_children"] += len(dropped)
            if kind != "both":
                other = "struct" if kind == "text" else "text"
                for index in dropped:
                    child = children[index][1]
                    keeper = children[first_here[child[kind]]][1] if child[kind] in first_here else kept[kind][child[kind]]
                    count["dropped_children_differing_in_other_key"] += keeper[other] != child[other]
            if scope == "search":
                count["global_duplicates_dropped"] += len({child[kind] for _, child in children}) - len(keep)
        count["selected_children"] += len(keep)
        for index in keep:
            tactic, child = children[index]
            if child["text"] in ancestors:
                count["cycle_children_rejected"] += 1
                continue
            queue.append((child, path + [tactic], ancestors | {child["text"]}))
            for k in KEY_NAMES:
                kept[k].setdefault(child[k], child)
        count["maximum_queue_size"] = max(count["maximum_queue_size"], len(queue))
    else:
        end = "queue_exhausted"
    count["expanded_nodes"] = expanded
    if len(groups) > expanded:
        problems.append("tactics were executed at nodes the replay never reaches")
    reason = row.get("stop_reason")
    if end == "budget_inside_node":
        if reason not in ("policy_timeout", "maximum_tactic_invocations") or (
                reason == "maximum_tactic_invocations" and len(transitions) < job["maximum_tactic_invocations"]):
            problems.append(f"the search stopped inside a node, but the receipt says {reason}")
    elif end != reason:
        problems.append(f"the replay ends with {end}, the receipt with {reason}")
    if len(transitions) > job["maximum_tactic_invocations"]:
        problems.append("more tactic calls than the budget")
    if (proof is not None) != (row.get("solved") is True) or proof != row.get("proof"):
        problems.append("the proof of the receipt is not the path of the replay")
    for name in REPLAYED_COUNTERS:
        if int(row.get(name, 0)) != int(count[name]):
            problems.append(f"{name}: receipt {row.get(name)}, replay {count[name]}")
    if sorted(observed["text"]) != row.get("unique_observed_endpoint_keys") \
            or len(observed["struct"]) != row.get("unique_observed_structure_count") \
            or len(observed["both"]) != row.get("unique_observed_both_count"):
        problems.append("the observed keys of the receipt are not those of its executed tactics")
    return {"counters": dict(count), "problems": problems, "children_with_goals": count["successful_nonterminal_transitions"],
            "distinct": {k: len(observed[k]) for k in KEY_NAMES}}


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


def own_projection(row: dict[str, Any]) -> dict[str, Any]:
    """What a text policy of Exp70 must share with the Exp68 run of the same root."""
    return {
        "solved": row.get("solved") is True, "proof": row.get("proof"),
        "tactic_invocations": row.get("tactic_invocations"), "expanded_nodes": row.get("expanded_nodes"),
        "stop_reason": row.get("stop_reason"),
        "transitions": [(t.get("expanded_node_ordinal"), t.get("parent_endpoint_key"), t.get("tactic"), t.get("kind"),
                         t.get("terminal"), t.get("endpoint_key")) for t in row.get("transition_rows") or []],
        "endpoint_keys": sorted(row.get("unique_observed_endpoint_keys") or []),
    }


def had_timeout(row: dict[str, Any]) -> bool:
    return row.get("stop_reason") == "policy_timeout" or int(row.get("tactic_timeouts", 0) or 0) > 0


def audit(root: Path, stage: str, exp68_results: str | None) -> dict[str, Any]:
    stage_dir = root / stage
    design = read_json(stage_dir / "frozen/design.json")
    assert_sealed(design, f"Exp70 {stage} design")
    validate_implementation_locks(design["implementation_locks"])
    analysis = read_json(stage_dir / "analysis/summary.json")
    assert_sealed(analysis, f"Exp70 {stage} analysis")
    target_rows = read_jsonl(stage_dir / "frozen/targets.jsonl")
    targets = {t["target_id"]: t for t in target_rows}
    jobs = read_jsonl(stage_dir / "frozen/jobs.jsonl")
    checks: dict[str, bool] = {
        "design_matches_frozen_files": file_sha256(stage_dir / "frozen/targets.jsonl") == design["targets_sha256"]
                                       and file_sha256(stage_dir / "frozen/jobs.jsonl") == design["jobs_sha256"],
        "analysis_belongs_to_design": analysis.get("design_record_sha256") == design["record_sha256"],
    }

    archive_path = find_archive(EXP68["results_name"], exp68_results)
    archive_ok = file_sha256(archive_path) == EXP68["results_sha256"] == design["exp68_results"]["sha256"]
    exp68_receipts: dict[tuple[str, str], dict[str, Any]] = {}
    with zipfile.ZipFile(archive_path) as z:
        prefix = f"{EXP68['prefix']}{stage}/"
        old_targets = [json.loads(line) for line in z.read(prefix + "frozen/targets.jsonl").decode("utf-8").splitlines()
                       if line.strip()]
        for line in z.read(prefix + "frozen/jobs.jsonl").decode("utf-8").splitlines():
            if not line.strip():
                continue
            old_job = json.loads(line)
            if old_job["policy"] in REPEATS_EXP68.values() and old_job["target_id"] in targets:
                exp68_receipts[(old_job["target_id"], old_job["policy"])] = json.loads(
                    z.read(f"{prefix}execution/jobs/{old_job['job_id']}.json").decode("utf-8"))
    checks["roots_are_the_exp68_roots"] = archive_ok and old_targets == target_rows

    receipts: dict[tuple[str, str], dict[str, Any]] = {}
    identities = accounting = attempts = True
    for job in jobs:
        row = read_json(stage_dir / "execution/jobs" / f"{job['job_id']}.json")
        assert_sealed(row, f"Exp70 job {job['job_id']}")
        identities = identities and row.get("job") == job and row.get("target_id") == job["target_id"] \
            and row.get("policy") == job["policy"] and job.get("pruning_key") == RULES[job["policy"]][1]
        if row.get("operational_failure") is not True:
            accounting = accounting and len(row.get("transition_rows") or []) == row.get("tactic_invocations")
            accounting = accounting and all(t.get("tactic") in targets[job["target_id"]]["candidate_panel"]
                                            for t in row.get("transition_rows") or [])
        attempts = attempts and row.get("attempt_ordinal") == 1 and row.get("scientific_retry_count") == 0 \
            and row.get("manual_reconciliation_count") == 0
        receipts[(job["target_id"], job["policy"])] = row
    checks.update({"job_identities_exact": identities, "transition_accounting_exact": accounting,
                   "single_attempts_without_retries": attempts,
                   "every_root_has_every_policy": len(receipts) == len(targets) * len(RULES)
                                                  and all((t, p) in receipts for t in targets for p in RULES)})

    replays: dict[tuple[str, str], dict[str, Any]] = {}
    replay_problems: dict[str, list[str]] = {}
    not_replayed = 0
    for (target_id, policy), row in receipts.items():
        if row.get("initial_endpoint_key") is None:
            not_replayed += 1
            if row.get("operational_failure") is not True:
                replay_problems[row["job_id"]] = ["a receipt without an initial state is not an operational failure"]
            continue
        result = replay(row, targets[target_id])
        replays[(target_id, policy)] = result
        if result["problems"]:
            replay_problems[row["job_id"]] = result["problems"][:8]
    checks["searches_replayed_as_their_policy"] = not replay_problems

    repo = Path(MATHLIB_REPO).expanduser().resolve()
    unit_cache: dict[str, dict[str, Any] | None] = {}
    unit_problems: dict[str, list[str]] = {}

    def unit_for(unit_id: str, target: dict[str, Any], tactics: list[str], kind: str) -> dict[str, Any] | None:
        if unit_id in unit_cache:
            return unit_cache[unit_id]
        path = stage_dir / "recompile/units" / f"{unit_id}.json"
        if not path.is_file():
            unit_problems[unit_id] = ["receipt missing"]
            unit_cache[unit_id] = None
            return None
        unit = read_json(path)
        assert_sealed(unit, f"Exp70 recompile {unit_id}")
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
    for policy in RULES:
        rows = [(t, receipts[(t, policy)]) for t in targets]
        value = {
            "solved_roots": sum(verified[(t, policy)] for t, _ in rows),
            "search_solved_roots": sum(r.get("solved") is True for _, r in rows),
            "multistep_solved_roots": sum(verified[(t, policy)] and (r.get("proof_length") or 0) >= 2 for t, r in rows),
            "tactic_invocations": sum(int(r.get("tactic_invocations", 0)) for _, r in rows),
            "expanded_nodes": sum(int(r.get("expanded_nodes", 0)) for _, r in rows),
            "operational_failure_roots": sum(r.get("operational_failure") is True for _, r in rows),
            "dropped_children": sum(int(replays[(t, policy)]["counters"].get("dropped_children", 0))
                                    for t, _ in rows if (t, policy) in replays),
            "dropped_children_differing_in_other_key": sum(
                int(replays[(t, policy)]["counters"].get("dropped_children_differing_in_other_key", 0))
                for t, _ in rows if (t, policy) in replays),
            "struct_key_unavailable": sum(int(replays[(t, policy)]["counters"].get("struct_key_unavailable", 0))
                                          for t, _ in rows if (t, policy) in replays),
        }
        recount[policy] = value
        metrics_ok = metrics_ok and all(reported[policy][k] == v for k, v in value.items())
    checks["policy_metrics_reconstructed"] = metrics_ok

    coverage_ok = True
    coverage_recount: dict[str, Any] = {}
    n = len(targets)
    for policy in PRUNING:
        for level in ("verified", "search"):
            losses = gains = 0
            for target_id in targets:
                full, pol = receipts[(target_id, "full")], receipts[(target_id, policy)]
                complete = full.get("coverage_evaluable") is True and pol.get("coverage_evaluable") is True
                if level == "verified":
                    complete = complete and control_ok[target_id]
                    fs, ps = verified[(target_id, "full")], verified[(target_id, policy)]
                else:
                    fs, ps = full.get("solved") is True, pol.get("solved") is True
                losses += (not complete) or (fs and not ps)
                gains += complete and ps and not fs
            z = 1.6448536269514722
            p = losses / n
            upper = (p + z * z / (2 * n) + z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / (1 + z * z / n)
            reported_cov = analysis["decisions"][policy][level]["coverage"]
            coverage_ok = coverage_ok and reported_cov["losses"] == losses and reported_cov["gains"] == gains and \
                abs(reported_cov["one_sided_95_upper"] - upper) < 1e-12
            coverage_recount[f"{policy}_{level}"] = {"losses": losses, "gains": gains, "one_sided_95_upper": upper}
        savings = [int(receipts[(t, "full")].get("tactic_invocations", 0)) - int(receipts[(t, policy)].get(
            "tactic_invocations", 0)) for t in targets if receipts[(t, "full")].get("efficiency_evaluable") is True
            and receipts[(t, policy)].get("efficiency_evaluable") is True]
        mean = statistics.fmean(savings) if savings else None
        reported_mean = analysis["decisions"][policy]["efficiency"]["paired_mean_full_minus_policy_tactic_invocations"]
        coverage_ok = coverage_ok and ((mean is None and reported_mean is None) or
                                       (mean is not None and reported_mean is not None and abs(mean - reported_mean) < 1e-9))
        coverage_recount[f"{policy}_mean_saving"] = mean
    checks["coverage_and_savings_reconstructed"] = coverage_ok

    comparison_ok = True
    comparison_recount = {}
    for both, text in COMPARED:
        solved = calls = dropped_other = 0
        for target_id in targets:
            a, b = receipts[(target_id, both)], receipts[(target_id, text)]
            complete = a.get("coverage_evaluable") is True and b.get("coverage_evaluable") is True
            solved += complete and verified[(target_id, both)] != verified[(target_id, text)]
            calls += complete and a.get("tactic_invocations") != b.get("tactic_invocations")
            if (target_id, text) in replays:
                dropped_other += int(replays[(target_id, text)]["counters"].get(
                    "dropped_children_differing_in_other_key", 0))
        value = {"roots_differing_in_solved": solved, "roots_differing_in_tactic_invocations": calls,
                 "children_dropped_by_text_with_other_structure": dropped_other}
        comparison_recount[f"{both}_vs_{text}"] = value
        reported_cmp = analysis["key_comparisons"][f"{both}_vs_{text}"]
        comparison_ok = comparison_ok and all(reported_cmp[k] == v for k, v in value.items())
    checks["key_comparisons_reconstructed"] = comparison_ok

    duplicates = {name: 0 for name in DUPLICATE_COUNTERS}
    children_with_goals = 0
    for target_id in targets:
        result = replays.get((target_id, "full"))
        if result is None or receipts[(target_id, "full")].get("operational_failure") is True:
            continue
        children_with_goals += result["children_with_goals"]
        for name in DUPLICATE_COUNTERS:
            duplicates[name] += int(result["counters"].get(name, 0))
    reported_dup = analysis["duplicate_statistics"]
    checks["duplicate_statistics_reconstructed"] = (
        reported_dup["children_with_goals"] == children_with_goals
        and all(reported_dup[name] == duplicates[name] for name in DUPLICATE_COUNTERS))

    agreement = {f: 0 for f in REPRODUCED}
    comparisons = all_agree = without_timeouts = without_timeouts_agree = 0
    for target_id in targets:
        for policy, old_policy in REPEATS_EXP68.items():
            old = exp68_receipts.get((target_id, old_policy))
            if old is None:
                continue
            new = receipts[(target_id, policy)]
            a, b = own_projection(new), own_projection(old)
            same = {f: a[f] == b[f] for f in REPRODUCED}
            comparisons += 1
            for f in REPRODUCED:
                agreement[f] += same[f]
            all_agree += all(same.values())
            if not (had_timeout(new) or had_timeout(old)):
                without_timeouts += 1
                without_timeouts_agree += all(same.values())
    reported_repro = analysis["reproduction_of_exp68"]
    checks["reproduction_counts_reconstructed"] = (
        comparisons == reported_repro["comparisons"] == len(targets) * len(REPEATS_EXP68)
        and all(agreement[f] == reported_repro["agreement"][f] for f in REPRODUCED)
        and all_agree == reported_repro["all_fields_agree"]
        and without_timeouts == reported_repro["comparisons_without_timeouts"]
        and without_timeouts_agree == reported_repro["comparisons_without_timeouts_all_fields_agree"])

    passed = all(checks.values())
    value = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage,
        "analysis_record_sha256": analysis["record_sha256"], "checks": checks,
        "searches_replayed": len(replays), "searches_not_replayed_operational_failures": not_replayed,
        "replay_problems": replay_problems, "recompilation_problems": unit_problems,
        "reconstructed_policy_metrics": recount, "reconstructed_coverage": coverage_recount,
        "reconstructed_key_comparisons": comparison_recount,
        "reconstructed_duplicate_statistics": dict(duplicates, children_with_goals=children_with_goals),
        "reconstructed_reproduction": {"comparisons": comparisons, "agreement": agreement,
                                       "all_fields_agree": all_agree, "comparisons_without_timeouts": without_timeouts,
                                       "comparisons_without_timeouts_all_fields_agree": without_timeouts_agree},
        "audit_passed": passed,
        "next_step": "Export." if passed else "STOP; the audit failed.",
    })
    atomic_json_dump(value, stage_dir / "audit/summary.json")
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--stage", required=True, choices=("pilot", "formal"))
    parser.add_argument("--exp68-results", help="default MZX/exports/ or MZX/" + EXP68["results_name"])
    args = parser.parse_args()
    result = audit(Path(args.artifact_root).resolve(), args.stage, args.exp68_results)
    print(json.dumps({k: result[k] for k in ("stage", "checks", "searches_replayed", "replay_problems",
                                             "recompilation_problems", "audit_passed", "next_step")},
                     indent=2, ensure_ascii=False))
