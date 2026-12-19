"""Independent audit of one analyzed Exp71 stage.

The audit recounts from the raw receipts with its own code and compares with
the analysis. It does not import analyze_exp71.py, experiment71_source.py or
the selection functions of experiment71_protocol.py.

- Roots. Every frozen target is an Exp68 target of the archive with the panel
  reduced by the audit's own statement of the rule, and its map from both key to
  next authored step is the one its requalification receipt gives.
- Receipts. Every receipt belongs to its frozen job, was a single attempt, and
  accounts for every tactic it ran; a new session starts only after a tactic
  timeout, and the number of restarts is the number of new sessions.
- Replay. Every search is replayed from its executed tactics alone: the queue
  is rebuilt with the audit's own statement of the policy (including the
  divergent choice), the authored step is placed by the both key of the node,
  and a child is rejected when its both key is an ancestor's. At every expanded
  node the recorded parent, the order of the candidates and the three keys must
  be what the replay expects. The counters, the proof and the stop reason of the
  receipt must follow.
- Recompilation. The modified file differs from the source only inside the
  declaration and in the appended #print axioms, and the stored Lean output
  gives the recorded verdict.
- Analysis. The policy totals, the losses and savings of the six pruning
  policies at both levels, the three root-by-root comparisons, the prediction of
  Theorem 1 and the duplicate statistics are recomputed and compared.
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

from experiment71_protocol import (
    ARTIFACT_ROOT, EXP68, MATHLIB_REPO, PROTOCOL_VERSION, VERSION, assert_sealed, atomic_json_dump, file_sha256,
    find_archive, read_json, read_jsonl, seal, validate_implementation_locks,
)

# The audit's own statement of the seven policies: where duplicates are looked for, by which key, which member.
RULES = {
    "full": (None, None, None),
    "sibling_text": ("node", "text", "first"),
    "sibling_text_divergent": ("node", "text", "divergent"),
    "sibling_both": ("node", "both", "first"),
    "sibling_struct": ("node", "struct", "first"),
    "global_text": ("search", "text", "first"),
    "global_both": ("search", "both", "first"),
}
PRUNING = tuple(name for name in RULES if name != "full")
PRIMARY = ("sibling_both", "global_both")
COMPARED = (("sibling_both", "sibling_text"), ("global_both", "global_text"), ("sibling_text_divergent", "sibling_text"))
NEAR_COPIES = ("ring_nf", "aesop (config := { maxRuleApplications := 16 })", "constructor <;> try assumption")
KEY_NAMES = ("text", "struct", "both")
WITNESS_RANK = 3
REPLAYED_COUNTERS = (
    "expanded_nodes", "successful_nonterminal_transitions", "lean_rejections", "tactic_timeouts", "selected_children",
    "cycle_children_rejected", "children_text_equal_to_ancestor_with_other_structure", "witness_injections",
    "maximum_queue_size", "sibling_duplicates_text", "sibling_duplicates_struct", "sibling_duplicates_both",
    "text_groups_split_by_structure", "structure_groups_split_by_text", "dropped_children",
    "dropped_children_differing_in_other_key", "global_duplicates_dropped", "divergent_choices",
    "struct_key_unavailable",
)
DUPLICATE_COUNTERS = ("sibling_duplicates_text", "sibling_duplicates_struct", "sibling_duplicates_both",
                      "text_groups_split_by_structure", "structure_groups_split_by_text")
INSIDE_NODE_STOPS = ("policy_timeout", "maximum_tactic_invocations", "session_restart_limit")


def canonical_sha(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                          .encode("utf-8")).hexdigest()


def own_both_key(text: str, struct: str) -> str:
    return canonical_sha({"canonicalizer": "exp70_both_v1", "text": text, "struct": struct})


def own_panel(exp68_panel: list[str], authored: list[str]) -> list[str]:
    return [t for t in exp68_panel if t in authored or t not in NEAR_COPIES]


def own_candidate_order(panel: list[str], witness: str | None) -> list[str]:
    if witness is None or witness not in panel:
        return list(panel)
    at = panel.index(witness)
    rest = panel[:at] + panel[at + 1:]
    rank = min(WITNESS_RANK, len(rest))
    return rest[:rank] + [witness] + rest[rank:]


def own_witness_map(receipt: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for step in receipt["steps"]:
        out.setdefault(own_both_key(step["before"]["text"], step["before"]["struct"]), step["tactic"])
    return out


def keep_indices(children: list[tuple[str, dict[str, Any]]], kind: str, member: str, scope: str,
                 kept_keys: dict[str, Any]) -> list[int]:
    """Indices of the children a pruning policy keeps, in production order."""
    groups: dict[str, list[int]] = {}
    for index, (_, child) in enumerate(children):
        groups.setdefault(child[kind], []).append(index)
    keep = []
    for value, members in groups.items():
        if scope == "search" and value in kept_keys:
            continue
        if member == "divergent":
            first = children[members[0]][1]["struct"]
            keep.append(next((i for i in members[1:] if children[i][1]["struct"] != first), members[0]))
        else:
            keep.append(members[0])
    return sorted(keep)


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
    if row.get("operational_failure") is not True and transitions:
        # At the restart limit, a session may have been opened whose replay timed out before any search tactic ran.
        if (restarts != generations[-1] and row.get("stop_reason") != "session_restart_limit") or restarts < generations[-1]:
            problems.append("the number of restarts is not the number of new sessions")
    if restarts > int(row["job"]["maximum_session_restarts"]):
        problems.append("more restarts than allowed")
    if len(row.get("restart_events") or []) != restarts:
        problems.append("restart events and restart count differ")
    return problems


def replay(row: dict[str, Any], target: dict[str, Any]) -> dict[str, Any]:
    """Rebuild one search from its executed tactics; return the recomputed counters and what does not fit."""
    problems: list[str] = check_sessions(row)
    scope, kind, member = RULES[row["policy"]]
    job = row["job"]
    panel = list(target["candidate_panel"])
    witness_of = target["live_witness_next_tactic_by_both"]
    transitions = row.get("transition_rows") or []
    groups: dict[int, list[dict[str, Any]]] = {}
    for t in transitions:
        groups.setdefault(int(t["expanded_node_ordinal"]), []).append(t)
    ordinals = [int(t["expanded_node_ordinal"]) for t in transitions]
    if ordinals != sorted(ordinals) or sorted(groups) != list(range(1, len(groups) + 1)):
        problems.append("the executed tactics are not grouped by consecutive expanded nodes")
    root = {"text": row.get("initial_endpoint_key"), "struct": row.get("initial_struct_key"),
            "both": row.get("initial_both_key")}
    if root["text"] != target["live_initial_endpoint_key"] or root["struct"] != target["live_initial_struct_key"]:
        problems.append("the initial keys are not those recorded for the root")
    if root["both"] != own_both_key(str(root["text"]), str(root["struct"])):
        problems.append("the initial both key is not text and structure")
    queue: collections.deque[tuple[dict[str, Any], list[str], frozenset[str], frozenset[str]]] = collections.deque(
        [(root, [], frozenset({root["both"]}), frozenset({root["text"]}))])
    kept = {k: {root[k]: root} for k in KEY_NAMES}
    observed = {k: {root[k]} for k in KEY_NAMES}
    count: collections.Counter[str] = collections.Counter(maximum_queue_size=1)
    count["struct_key_unavailable"] = int(str(root["struct"]).startswith("unavailable:"))
    expanded, proof, end = 0, None, None
    while queue:
        if expanded >= job["maximum_expanded_nodes"]:
            end = "maximum_expanded_nodes"
            break
        if expanded == len(groups) and row.get("stop_reason") == "policy_timeout" and row.get("expanded_nodes") == expanded:
            end = "policy_timeout"
            break
        keys, path, ancestors_both, ancestors_text = queue.popleft()
        if len(path) >= job["maximum_search_depth"]:
            continue
        expanded += 1
        witness = witness_of.get(keys["both"])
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
            end = "budget_inside_node"
            break
        for k in KEY_NAMES:
            count[f"sibling_duplicates_{k}"] += len(children) - len({child[k] for _, child in children})
        structures_of_text: dict[str, set[str]] = collections.defaultdict(set)
        texts_of_structure: dict[str, set[str]] = collections.defaultdict(set)
        for _, child in children:
            structures_of_text[child["text"]].add(child["struct"])
            texts_of_structure[child["struct"]].add(child["text"])
        count["text_groups_split_by_structure"] += sum(len(v) > 1 for v in structures_of_text.values())
        count["structure_groups_split_by_text"] += sum(len(v) > 1 for v in texts_of_structure.values())
        if kind is None:
            keep = list(range(len(children)))
        else:
            keep = keep_indices(children, kind, member, scope, kept[kind])
            kept_here = {children[i][1][kind]: children[i][1] for i in keep}
            firsts: dict[str, int] = {}
            for index, (_, child) in enumerate(children):
                firsts.setdefault(child[kind], index)
            count["divergent_choices"] += sum(i != firsts[children[i][1][kind]] for i in keep)
            dropped = [index for index in range(len(children)) if index not in keep]
            count["dropped_children"] += len(dropped)
            if kind != "both":
                other = "struct" if kind == "text" else "text"
                for index in dropped:
                    child = children[index][1]
                    keeper = kept_here.get(child[kind]) or kept[kind][child[kind]]
                    count["dropped_children_differing_in_other_key"] += keeper[other] != child[other]
            if scope == "search":
                count["global_duplicates_dropped"] += len({child[kind] for _, child in children}) - len(keep)
        count["selected_children"] += len(keep)
        for index in keep:
            tactic, child = children[index]
            if child["both"] in ancestors_both:
                count["cycle_children_rejected"] += 1
                continue
            count["children_text_equal_to_ancestor_with_other_structure"] += child["text"] in ancestors_text
            queue.append((child, path + [tactic], ancestors_both | {child["both"]}, ancestors_text | {child["text"]}))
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
        if reason not in INSIDE_NODE_STOPS or (
                reason == "maximum_tactic_invocations" and len(transitions) < job["maximum_tactic_invocations"]) or (
                reason == "session_restart_limit" and int(row.get("session_restarts", 0)) !=
                int(job["maximum_session_restarts"])):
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


def had_timeout(row: dict[str, Any]) -> bool:
    return (row.get("stop_reason") in ("policy_timeout", "session_restart_limit")
            or int(row.get("tactic_timeouts", 0) or 0) > 0 or int(row.get("session_restarts", 0) or 0) > 0)


def check_roots(root: Path, stage: str, targets: list[dict[str, Any]], design: dict[str, Any],
                archive_path: Path) -> tuple[bool, list[str]]:
    problems = []
    if file_sha256(archive_path) != EXP68["results_sha256"] or design["exp68_results"]["sha256"] != EXP68["results_sha256"]:
        return False, ["not the Exp68 results archive"]
    with zipfile.ZipFile(archive_path) as z:
        old = {}
        for line in z.read(f"{EXP68['prefix']}{stage}/frozen/targets.jsonl").decode("utf-8").splitlines():
            if line.strip():
                value = json.loads(line)
                old[value["target_id"]] = value
    old_order = list(old)
    frozen_order = [t["target_id"] for t in targets]
    if [t for t in old_order if t in set(frozen_order)] != frozen_order:
        problems.append("the frozen roots are not Exp68 roots in Exp68 order")
    excluded = {row["target_id"] for row in design["requalification_excluded"]}
    if set(frozen_order) | excluded != set(old_order) or set(frozen_order) & excluded:
        problems.append("frozen and excluded roots do not make up the Exp68 roots")
    added = {"version", "protocol_version", "record_sha256", "candidate_panel", "candidate_panel_sha256",
             "exp68_target_record_sha256", "exp68_requalification_receipt_sha256", "exp68_candidate_panel",
             "exp68_candidate_panel_sha256", "removed_generic_tactics", "exp68_generic_tactics_at_root",
             "exp68_live_witness_steps", "frame_target_record_sha256", "requalification_receipt",
             "requalification_receipt_sha256", "live_initial_struct_key", "live_initial_both_key",
             "live_witness_keys", "live_witness_next_tactic_by_both", "live_witness_both_map_sha256",
             "witness_recognized_by"}
    for target in targets:
        source = old.get(target["target_id"])
        if source is None:
            continue
        for key, value in source.items():
            if key not in added and target.get(key) != value:
                problems.append(f"{target['target_id']}: field {key} differs from Exp68")
        if target["exp68_candidate_panel"] != source["candidate_panel"] or target["candidate_panel"] != own_panel(
                source["candidate_panel"], list(source["authored_witness_tactics"])):
            problems.append(f"{target['target_id']}: the panel is not the Exp68 panel without the near copies")
        receipt_path = root / target["requalification_receipt"]
        if not receipt_path.is_file() or file_sha256(receipt_path) != target["requalification_receipt_sha256"]:
            problems.append(f"{target['target_id']}: requalification receipt missing or changed")
            continue
        receipt = read_json(receipt_path)
        assert_sealed(receipt, f"Exp71 requalification {target['target_id']}")
        if receipt.get("qualified") is not True or receipt.get("search_policies_executed") != 0:
            problems.append(f"{target['target_id']}: the receipt does not qualify the root")
        if own_witness_map(receipt) != target["live_witness_next_tactic_by_both"]:
            problems.append(f"{target['target_id']}: the both-key witness map is not the receipt's")
        if [s["tactic"] for s in receipt["steps"]] != list(source["authored_witness_tactics"]):
            problems.append(f"{target['target_id']}: the receipt does not replay the authored proof")
        steps = target["exp68_live_witness_steps"]
        for step, mine in zip(steps, receipt["steps"]):
            if mine["before"]["text"] != step["before_endpoint_key"] or (
                    mine.get("after") is not None and mine["after"]["text"] != step["after_endpoint_key"]):
                problems.append(f"{target['target_id']}: a text key of the replay differs from Exp68")
                break
    return not problems, problems[:20]


def audit(root: Path, stage: str, exp68_results: str | None) -> dict[str, Any]:
    stage_dir = root / stage
    design = read_json(stage_dir / "frozen/design.json")
    assert_sealed(design, f"Exp71 {stage} design")
    validate_implementation_locks(design["implementation_locks"])
    analysis = read_json(stage_dir / "analysis/summary.json")
    assert_sealed(analysis, f"Exp71 {stage} analysis")
    target_rows = read_jsonl(stage_dir / "frozen/targets.jsonl")
    targets = {t["target_id"]: t for t in target_rows}
    jobs = read_jsonl(stage_dir / "frozen/jobs.jsonl")
    checks: dict[str, bool] = {
        "design_matches_frozen_files": file_sha256(stage_dir / "frozen/targets.jsonl") == design["targets_sha256"]
                                       and file_sha256(stage_dir / "frozen/jobs.jsonl") == design["jobs_sha256"],
        "analysis_belongs_to_design": analysis.get("design_record_sha256") == design["record_sha256"],
    }
    roots_ok, root_problems = check_roots(root, stage, target_rows, design,
                                          find_archive(EXP68["results_name"], exp68_results))
    checks["roots_are_requalified_exp68_roots_without_near_copies"] = roots_ok

    receipts: dict[tuple[str, str], dict[str, Any]] = {}
    identities = accounting = attempts = True
    for job in jobs:
        row = read_json(stage_dir / "execution/jobs" / f"{job['job_id']}.json")
        assert_sealed(row, f"Exp71 job {job['job_id']}")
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
        assert_sealed(unit, f"Exp71 recompile {unit_id}")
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
            "session_restarts": sum(int(r.get("session_restarts", 0)) for _, r in rows),
        }
        for name in ("dropped_children", "dropped_children_differing_in_other_key", "divergent_choices",
                     "struct_key_unavailable", "cycle_children_rejected"):
            value[name] = sum(int(replays[(t, policy)]["counters"].get(name, 0)) for t, _ in rows if (t, policy) in replays)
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
    for a_policy, b_policy in COMPARED:
        solved = calls = dropped_other = divergent_roots = 0
        for target_id in targets:
            a, b = receipts[(target_id, a_policy)], receipts[(target_id, b_policy)]
            complete = a.get("coverage_evaluable") is True and b.get("coverage_evaluable") is True
            solved += complete and verified[(target_id, a_policy)] != verified[(target_id, b_policy)]
            calls += complete and a.get("tactic_invocations") != b.get("tactic_invocations")
            if (target_id, b_policy) in replays:
                dropped_other += int(replays[(target_id, b_policy)]["counters"].get(
                    "dropped_children_differing_in_other_key", 0))
            if (target_id, a_policy) in replays:
                divergent_roots += int(replays[(target_id, a_policy)]["counters"].get("divergent_choices", 0)) > 0
        value = {"roots_differing_in_solved": solved, "roots_differing_in_tactic_invocations": calls,
                 "children_dropped_by_b_with_other_structure": dropped_other,
                 "roots_where_a_kept_a_member_other_than_the_first": divergent_roots}
        comparison_recount[f"{a_policy}_vs_{b_policy}"] = value
        reported_cmp = analysis["key_comparisons"][f"{a_policy}_vs_{b_policy}"]
        comparison_ok = comparison_ok and all(reported_cmp[k] == v for k, v in value.items())
    checks["root_by_root_comparisons_reconstructed"] = comparison_ok

    prediction_ok = True
    prediction_recount = {}
    for policy in PRIMARY:
        checked = exceptions = confounded = 0
        for target_id in targets:
            full, pol = receipts[(target_id, "full")], receipts[(target_id, policy)]
            if not (verified[(target_id, "full")] and full.get("coverage_evaluable") is True
                    and pol.get("coverage_evaluable") is True):
                continue
            if had_timeout(full) or had_timeout(pol):
                confounded += 1
                continue
            checked += 1
            exceptions += not (verified[(target_id, policy)]
                               and int(pol["tactic_invocations"]) <= int(full["tactic_invocations"])
                               and int(pol["expanded_nodes"]) <= int(full["expanded_nodes"])
                               and pol.get("proof") == full.get("proof"))
        reported_pred = analysis["theorem1_predictions"][policy]
        prediction_recount[policy] = {"roots_checked": checked, "exceptions": exceptions,
                                      "roots_with_a_timeout_or_restart": confounded}
        prediction_ok = prediction_ok and reported_pred["roots_checked"] == checked and \
            len(reported_pred["exceptions"]) == exceptions and reported_pred["roots_with_a_timeout_or_restart"] == confounded
    checks["theorem1_predictions_reconstructed"] = prediction_ok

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

    passed = all(checks.values())
    value = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage,
        "analysis_record_sha256": analysis["record_sha256"], "checks": checks, "root_problems": root_problems,
        "searches_replayed": len(replays), "searches_not_replayed_operational_failures": not_replayed,
        "replay_problems": replay_problems, "recompilation_problems": unit_problems,
        "reconstructed_policy_metrics": recount, "reconstructed_coverage": coverage_recount,
        "reconstructed_comparisons": comparison_recount, "reconstructed_theorem1_predictions": prediction_recount,
        "reconstructed_duplicate_statistics": dict(duplicates, children_with_goals=children_with_goals),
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
    print(json.dumps({k: result[k] for k in ("stage", "checks", "root_problems", "searches_replayed", "replay_problems",
                                             "recompilation_problems", "audit_passed", "next_step")},
                     indent=2, ensure_ascii=False))
