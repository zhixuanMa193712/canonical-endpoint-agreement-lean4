"""Freeze the continuations of the Exp73 pilot or formal stage before any of them runs.

The freeze refuses unless the roots, the measurement, the pairs and the anchor generation of
the stage are complete and unchanged, and, for the formal stage, the pilot passed its gate. For
the pilot it runs, with real Lean, the test cases of the Exp69 continuation mode (which must
give the recorded outcomes) and the composed-step cases of Exp73 (which must agree with the
same tactics run one after the other).

For every member of a kept pair it fixes the next tactics:
1. the 23 programs, in their Exp65 order;
2. for every class in which the member has a kept pair, the distinct BFS-Prover-V2 samples at
   the anchor of its group in that class;
3. exact n, clear n and revert n for every accessible hypothesis name of the members of kept
   pairs in that group.
A tactic in several groups runs once. Every pair is compared on the tactics of its own groups,
which both of its members run. Jobs run up to 8 members of a root per Lean process; the pilot
runs every job a second time with members and tactics in reverse order. Never overwrites.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from experiment73_protocol import (
    ARTIFACT_ROOT, BOOTSTRAP_REPLICATES, BOOTSTRAP_SEED, CLASS_KEY, CLASSES, COMPARISONS, CONFIRM_PER_CELL,
    CONFIRM_SEED, CONTINUATION_CHUNK, CONTINUATION_TIMEOUT, DEFAULT_JOBS, FAIL_SHARE_MAX, GROUPS,
    INFORMATION_MIN_STATES, LEAN_FILE_NAME, PACKAGE_ROOT, PAIR_SEED, PAIRS_PER_ROOT, PROBES, PROGRAMS,
    PROTOCOL_VERSION, PUSH_ITEMS, PUSH_LEVEL2_PER_ITEM, PUSH_SEED, ROOT_FIELDS, SAMPLES_PER_ANCHOR, SAMPLING, STAGES,
    TARGET_TOOLCHAIN, TESTED, TWOSTEP_ITEMS, TWOSTEP_SEED, VERSION, atomic_json_dump, file_sha256,
    implementation_locks, json_sha256, probe_tactics, read_json, read_jsonl, sealed_receipt, seal, write_once_jsonl,
)
from generate_exp73 import load_generation

ANALYSIS_PLAN = {
    "comparisons": {
        "strict": "primary: corrected text and structure both equal",
        "text": "corrected text alone", "struct": "structure alone",
        "text69": "the textual key of Exp65 to Exp69 (internal names merged into one token)",
        "named": "descriptive: the earlier proposal (structure with hypothesis names, instances by class)"},
    "corrected_text": "?m.N, ?u.N, _uniq.N, _fvar.N, _let_match.N, _match.N, _auxLemma.N, _proof_N and the "
                      "superscripts after a hygiene mark renumbered in order of first occurrence, one sequence per "
                      "kind; white space as in the manuscript",
    "pairs": f"per state, at most {PAIRS_PER_ROOT} pairs of the classes strict, text_only and struct_only, "
             f"chosen by SHA-256 with seed {PAIR_SEED}",
    "tested": {c: list(t) for c, t in TESTED.items()},
    "groups": {"programs": "the 23 programs", "model": f"{SAMPLES_PER_ANCHOR} samples of BFS-Prover-V2 at the "
               "anchor of the pair's group", "names": "exact n, clear n, revert n for the accessible names of the "
               "group", "any": "the union"},
    "failure": "a next tactic of the pair's groups succeeds on one state only, or succeeds on both with results "
               "that the comparison distinguishes",
    "idle": "a failure in which the tactic succeeds on one state only and its result equals, under the "
            "comparison, the state it started from (Definition 2); counted separately, fixed before the data",
    "primary": {
        "unit": "a state (root) with at least one compared strict pair",
        "failing_state": "a state at which some strict pair has a failure under the strict comparison that is "
                         "not idle, over all next tactics of the pair",
        "information": f"at least {INFORMATION_MIN_STATES} states; otherwise the result is reported without a "
                       "decision",
        "decision": f"pass when the one-sided 95% upper Wilson bound of failing states / states is at most "
                    f"{FAIL_SHARE_MAX}",
    },
    "secondary": [
        "pairs: the failure share with repositories weighted equally and states equally within a repository; "
        f"two-level bootstrap (repositories, then states), seed {BOOTSTRAP_SEED}, {BOOTSTRAP_REPLICATES} replicates",
        "the number of states and repositories behind the failures",
        "by the sources of the pair (programs, BFS-Prover-V2) and the group of next tactics, with and without idle "
        "steps",
        "every comparison for every class, as in Exp69 (Wilson intervals)",
        "the strict pairs under the textual key of Exp69: failures that only the old numbering produces",
    ],
    "followups": {
        "twostep": f"{TWOSTEP_ITEMS} strict pairs (seed {TWOSTEP_SEED}), each with one next tactic that succeeded "
                   "on both with equal results and left goals; both results get the programs and the name probes "
                   "again; failures as above",
        "push": f"Exp69 pairs whose textual-key failures were idle or numbering only: {PUSH_ITEMS} pairs (seed "
                f"{PUSH_SEED}) with one such tactic each, then the programs and the name probes on the two states "
                f"after it (level 1) and, for up to {PUSH_LEVEL2_PER_ITEM} tactics per pair that agreed at level 1, "
                "once more (level 2); reported descriptively",
    },
    "confirmation": f"up to {CONFIRM_PER_CELL} failures per comparison, class and group (seed {CONFIRM_SEED}) and "
                    "the shortest of every comparison, kind and group are executed again in isolation; reported, "
                    "the decision uses the observed failures",
    "pilot_gate": "every pilot job complete; the forward and reverse runs give the same outcome for every member "
                  "and next tactic; the Lean test cases matched and the composed-step cases agree",
}


def run_cases(out_dir: Path) -> dict[str, Any]:
    tests = PACKAGE_ROOT / "tests"
    proc = subprocess.run([sys.executable, str(tests / "run_continuation_cases.py"), str(PACKAGE_ROOT / LEAN_FILE_NAME),
                           str(out_dir / "continuation"), "--expected", str(tests / "continuation_cases_expected.json")],
                          cwd=tests, capture_output=True, text=True, timeout=3600)
    prefix = subprocess.run([sys.executable, str(tests / "run_prefix_cases.py"), str(PACKAGE_ROOT / LEAN_FILE_NAME),
                             str(out_dir / "prefix")], cwd=tests, capture_output=True, text=True, timeout=3600)
    return {"continuation_cases_matched": proc.returncode == 0, "prefix_cases_agree": prefix.returncode == 0,
            "matched": proc.returncode == 0 and prefix.returncode == 0,
            "stdout_tail": (proc.stdout[-1500:] + "\n" + prefix.stdout[-1500:]),
            "stderr_tail": (proc.stderr[-1500:] + "\n" + prefix.stderr[-1500:])}


def plan_stage(root: Path, stage: str) -> tuple[dict[str, dict], list[dict], list[dict]]:
    members = {m["member_id"]: m for m in read_jsonl(root / "frame" / stage / "members.jsonl")}
    pairs = read_jsonl(root / "frame" / stage / "pairs.jsonl")
    generation = load_generation(root, stage, "anchors")
    group_names: dict[tuple[str, str, str], set[str]] = defaultdict(set)
    for p in pairs:
        for x in (p["a"], p["b"]):
            group_names[(p["root_id"], p["class"], p["group"])].update(members[x]["names"])
    labels: dict[str, dict[str, list[str]]] = {}
    frozen_pairs = []
    for p in pairs:
        anchor = generation[p["anchor_id"]]
        groups = {"programs": list(PROGRAMS), "model": list(anchor.get("tactics") or []),
                  "names": probe_tactics(group_names[(p["root_id"], p["class"], p["group"])])}
        for x in (p["a"], p["b"]):
            mine = labels.setdefault(x, {t: ["programs"] for t in PROGRAMS})
            for g in ("model", "names"):
                for t in groups[g]:
                    mine.setdefault(t, [])
                    if f"{g}:{p['class']}" not in mine[t]:
                        mine[t].append(f"{g}:{p['class']}")
        frozen_pairs.append(dict(p, tactics=groups, anchor_status=anchor["status"]))
    plans = {mid: {"member_id": mid, "root_id": members[mid]["root_id"], "tactic": members[mid]["tactic"],
                   "index": members[mid]["index"], "continuations": list(lab), "labels": lab}
             for mid, lab in labels.items()}
    return plans, frozen_pairs, list(members.values())


def freeze(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    stage = args.stage
    out = root / "frozen" / stage
    design_path = out / "design.json"
    if design_path.exists():
        raise FileExistsError(f"Exp73 {stage} already frozen: {design_path}")
    sealed_receipt(root / "frame" / stage / "receipt.json", f"Exp73 {stage} roots")
    pairs_receipt = sealed_receipt(root / "frame" / stage / "pairs_receipt.json", f"Exp73 {stage} pairs")
    if pairs_receipt["measure_summary_sha256"] != file_sha256(root / "measure" / stage / "summary.json"):
        raise ValueError("the pairs belong to another measurement")
    generation_receipt = file_sha256(root / "generation" / stage / "anchors_receipt.json")
    cases, pilot_sha = None, None
    if stage == "pilot":
        cases = run_cases(out / "lean_cases")
        if not cases["matched"]:
            raise ValueError(f"the Lean test cases did not pass:\n{cases['stdout_tail']}\n{cases['stderr_tail']}")
    else:
        pilot = sealed_receipt(root / "analysis/pilot/summary.json", "Exp73 pilot analysis")
        if pilot.get("pilot_go") is not True:
            raise ValueError("the Exp73 pilot did not pass its gate")
        pilot_sha = file_sha256(root / "analysis/pilot/summary.json")
    plans, pairs, _ = plan_stage(root, stage)
    roots = {r["root_id"]: r for r in read_jsonl(root / "frame" / stage / "roots.jsonl")}
    jobs = []
    for root_id in sorted({p["root_id"] for p in pairs}):
        ids = sorted((mid for mid, p in plans.items() if p["root_id"] == root_id), key=lambda m: plans[m]["index"])
        for order in (("forward", "reverse") if stage == "pilot" else ("forward",)):
            seq = ids if order == "forward" else ids[::-1]
            for k in range(0, len(seq), CONTINUATION_CHUNK):
                branches = [{"member_id": mid, "tactic": plans[mid]["tactic"],
                             "continuations": plans[mid]["continuations"] if order == "forward"
                             else plans[mid]["continuations"][::-1]} for mid in seq[k:k + CONTINUATION_CHUNK]]
                jobs.append({"job_id": json_sha256(["continue", stage, root_id, order, k])[:24], "root_id": root_id,
                             "order": order, "root": {f: roots[root_id][f] for f in ROOT_FIELDS},
                             "branches": branches})
    if not pairs:
        raise ValueError(f"no Exp73 {stage} pair")
    write_once_jsonl(list(plans.values()), out / "members.jsonl", f"Exp73 {stage} plans")
    write_once_jsonl(pairs, out / "pairs.jsonl", f"Exp73 {stage} frozen pairs")
    write_once_jsonl(jobs, out / "jobs.jsonl", f"Exp73 {stage} jobs")
    groups = Counter(lab.split(":")[0] for p in plans.values() for labs in p["labels"].values() for lab in labs)
    value = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage,
        "frozen_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "toolchain": TARGET_TOOLCHAIN, "lean_worker_sha256": file_sha256(PACKAGE_ROOT / LEAN_FILE_NAME),
        "frame_receipt_sha256": file_sha256(root / "frame" / stage / "receipt.json"),
        "pairs_receipt_sha256": file_sha256(root / "frame" / stage / "pairs_receipt.json"),
        "anchors_generation_receipt_sha256": generation_receipt, "pilot_analysis_sha256": pilot_sha,
        "lean_cases": cases, "pairs": len(pairs), "pairs_by_class": dict(Counter(p["class"] for p in pairs)),
        "members": len(plans), "roots": len({p["root_id"] for p in pairs}),
        "continuations": sum(len(p["continuations"]) for p in plans.values()),
        "continuations_by_group": dict(groups), "jobs": len(jobs),
        "files": {name: file_sha256(out / name) for name in ("members.jsonl", "pairs.jsonl", "jobs.jsonl")},
        "programs": list(PROGRAMS), "probes": list(PROBES), "groups": list(GROUPS), "classes": list(CLASSES),
        "class_keys": CLASS_KEY, "comparisons": COMPARISONS, "sampling": SAMPLING,
        "decision": {"fail_share_max": FAIL_SHARE_MAX, "information_min_states": INFORMATION_MIN_STATES,
                     "one_sided_level": 0.95},
        "resources": {"members_per_process": CONTINUATION_CHUNK, "default_parallel": DEFAULT_JOBS,
                      "process_timeout_seconds": CONTINUATION_TIMEOUT,
                      "heartbeats": "the root file's limit, for each branch and each next tactic separately",
                      "attempts_per_job": 1, "operational_retry": "one sequential retry for a Lean process "
                      "killed by a signal; timeouts and every other outcome are final"},
        "analysis_plan": ANALYSIS_PLAN, "implementation_locks": implementation_locks(),
    })
    atomic_json_dump(value, design_path)
    print(json.dumps({k: value[k] for k in ("stage", "roots", "members", "pairs", "pairs_by_class", "continuations",
                                            "continuations_by_group", "jobs")}
                     | {"design_sha256": file_sha256(design_path), "lean_cases_matched": (cases or {}).get("matched")},
                     indent=2))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--stage", required=True, choices=STAGES)
    return parser.parse_args()


if __name__ == "__main__":
    freeze(parse_args())
