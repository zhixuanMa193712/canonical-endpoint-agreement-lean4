"""Freeze the Exp67 protocol before any formal candidate is executed in Lean.

The protocol binds the package code, the generation protocol, the formal
samples and candidates, the verified checkouts, the preflight receipt, the
strict success rule, the analysis plan and the resource limits. An existing
protocol is never overwritten: an infrastructure fix after freezing uses a new
artifact root with a fix suffix.

It also fixes the comparison at the same roots: the fix1 exports of Exp65 and
Exp66, which used the same measurement program (version 2). Each archive must
be the fix1 of the first root the inputs were built from, carry the Exp65 or
Exp66 frame, and have passed its audit and its fix1 comparison; its hash is
recorded and the analysis reads only that archive.

One exception is reviewed here, not waived. The fix1 comparison flags every
difference outside the kernel fields. When the only failed audit check is that
comparison, every flagged row is examined again against the first root: a
difference is accepted only if it is in the text of a failure message, both
messages report the heartbeat limit, and every outcome field of the branch is
the same. (Lean counts heartbeats as allocations; the corrected kernel check
allocates differently in the same process, so a branch that exhausts the limit
in both runs can stop at another function.) Any other difference stops the
freeze. The accepted differences are recorded in the protocol.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import zipfile
from pathlib import Path
from typing import Any

from experiment67_protocol import (
    ARTIFACT_ROOT, BOOTSTRAP_REPLICATES, BOOTSTRAP_SEED, CHUNK_SIZE, DEFAULT_JOBS, DEFAULT_LEAN_TIMEOUT,
    EXP65_LEAN_WORKER_SHA256, EXP65_ROOT, EXP66_ROOT, GENERATION_FILES, IMPLEMENTATION_GROUP_EXTENDED, MZX_ROOT, PACKAGE_ROOT,
    PANEL_RESULTS, PROTOCOL_VERSION, STRICT_RULE, TARGET_TOOLCHAIN, VERSION, assert_sealed, atomic_json_dump,
    file_sha256, implementation_locks, read_json, safe_slug, seal,
)

FROZEN_FILES = ("inputs/receipt.json", "inputs/formal.jsonl", "frozen/generation_protocol.json",
                "generation/formal/receipt.json", "candidates/formal.jsonl", "candidates/formal_receipt.json",
                "environment/preparation.json", "environment/checkout_map.json", "preflight/preflight.json")

ANALYSIS_PLAN = {
    "models": {"bfs_prover_v2_7b": "primary", "reprover_byt5_small": "control"},
    "arms": {"start": "Exp65 roots at theorem starts", "middle": "Exp66 roots",
             "all": "every formal root (start, middle, and Exp65 roots not at a theorem start)"},
    "frames": ["case_series", "strict_frame"],
    "criteria": {"strict": "the frozen strict rule of Exp65 (primary)", "lenient": "the archived rule"},
    "representations": ["text", "struct"],
    "root_evaluable": "every chunk of the root and model has a row that is evaluable under the criterion",
    "per_root": {
        "b": "distinct candidates of the model at the root",
        "k": "candidates that succeed under the criterion and reach a changed state with goals remaining",
        "u": "distinct states among those k",
        "duplicate_share": "(k - u) / k, defined when k >= 1",
        "saved_calls": "b * (k - u), the calls endpoint selection saves one level further down",
        "witness": "two textually different candidates that succeed and reach the same changed state; "
                   "nonterminal when that state has goals remaining",
        "witness_classes": "same tactic name; different names in the same implementation group; "
                           "different implementation groups (groups in IMPLEMENTATION_GROUP_EXTENDED)",
        "duplicate_composition": "each of the k - u duplicates classified against the first candidate, in "
                                 "candidate order, that reached the same state",
    },
    "primary": "for BFS-Prover-V2 under the strict rule: the repository-equal-weight mean duplicate share "
               "and the nonterminal positive rate, by arm and frame, textual and structural representation",
    "secondary": ["the same for ReProver", "the paired difference BFS-Prover minus ReProver per root",
                  "the paired difference model minus the 23-program panel per root (nonterminal positive "
                  "with two different tactic names, and duplicate share)", "the witness classes and the "
                  "duplicate composition", "saved calls", "the lenient rule"],
    "intervals": "two-level bootstrap (repositories, then roots within repositories) with shared indices",
    "sensitivity": ["only the sixteen most frequent candidates of each root and model"],
    "implementation_groups": IMPLEMENTATION_GROUP_EXTENDED,
    "bootstrap_seed": BOOTSTRAP_SEED, "bootstrap_replicates": BOOTSTRAP_REPLICATES,
}


HEARTBEAT_MESSAGE = "maximum number of heartbeats"
VOLATILE_ROW_KEYS = {"record_sha256", "elapsed_seconds_descriptive", "lean_source_sha256", "worker_version",
                     "config_sha256", "process"}
KERNEL_RUN_KEYS = {"kernelChecked", "kernelOk", "kernel_error"}
DERIVED_BRANCH_KEYS = {"strict_success", "strict_failure_reason", "strict_changed"}
DERIVED_ROOT_KEYS = {"strict_authored_replay_ok", "strict_evaluable"}
MESSAGE_FIELDS = {"diagnostic", "error"}


def _differences(old: Any, new: Any, path: str = "") -> list[str]:
    if type(old) is not type(new):
        return [path]
    if isinstance(old, dict):
        out: list[str] = []
        for key in sorted(set(old) | set(new)):
            out.extend([f"{path}/{key}"] if key not in old or key not in new
                       else _differences(old[key], new[key], f"{path}/{key}"))
        return out
    if isinstance(old, list):
        if len(old) != len(new):
            return [f"{path}#length"]
        return [d for i, (a, b) in enumerate(zip(old, new)) for d in _differences(a, b, f"{path}[{i}]")]
    return [] if old == new else [path]


def _kernel_check_failed(run: dict[str, Any] | None) -> bool:
    return bool(run) and run.get("goalCount") == 0 and run.get("kernelOk") is not True


def review_unexpected(path: Path, prefix: str, first_root: Path) -> dict[str, Any]:
    """Accept only heartbeat-message differences with identical outcomes; raise on anything else."""
    accepted: list[dict[str, Any]] = []
    with zipfile.ZipFile(path) as archive:
        comparison = json.loads(archive.read(prefix + "comparison/fix1_comparison.json").decode("utf-8"))
        if comparison.get("frame_identical") is not True or comparison.get("rows_missing"):
            raise ValueError(f"{path.name}: the fix1 frame or rows are incomplete")
        if comparison["rows_with_unexpected_differences"] != len(comparison["unexpected"]):
            raise ValueError(f"{path.name}: the list of flagged rows is truncated")
        roots = {r["root_id"]: r for r in json.loads(archive.read(prefix + "frame/roots.json").decode("utf-8"))}

        def message(ref: dict[str, Any], new: bool) -> str:
            relative = f"content_store/diagnostic/{ref['sha256'][:2]}/{ref['sha256']}.txt"
            if new:
                return archive.read(prefix + relative).decode("utf-8")
            return (first_root / relative).read_text(encoding="utf-8")

        for flagged in comparison["unexpected"]:
            r = roots[flagged["root_id"]]
            tail = f"execution/rows/{r['frame']}/{safe_slug(r['slug'])}/{r['rid']}.json"
            old = read_json(first_root / tail)
            new = json.loads(archive.read(prefix + tail).decode("utf-8"))
            for key in sorted(set(old) | set(new)):
                if key in VOLATILE_ROW_KEYS or key in DERIVED_ROOT_KEYS or key in ("authored", "branches"):
                    continue
                if old.get(key) != new.get(key):
                    raise ValueError(f"unexplained difference at {flagged['root_id']}: {key}")
            for key in ("returncode", "resource_limit_status"):
                if (old.get("process") or {}).get(key) != (new.get("process") or {}).get(key):
                    raise ValueError(f"unexplained difference at {flagged['root_id']}: process/{key}")
            if len(old.get("branches") or []) != len(new.get("branches") or []):
                raise ValueError(f"unexplained difference at {flagged['root_id']}: branch count")
            authored_kernel = False
            pairs = [("authored", old["authored"], new["authored"])] + [
                ("candidate", a, b) for a, b in zip(old["branches"], new["branches"])]
            for source, a, b in pairs:
                if a.get("tactic") != b.get("tactic"):
                    raise ValueError(f"unexplained difference at {flagged['root_id']}: branch order")
                for diff in _differences(a, b):
                    parts = diff.strip("/").split("/")
                    top = parts[0]
                    if top in ("strict", "audit") and len(parts) > 1 and parts[1] in KERNEL_RUN_KEYS \
                            and _kernel_check_failed(a.get(top)):
                        authored_kernel |= source == "authored"
                        continue
                    if top in DERIVED_BRANCH_KEYS and _kernel_check_failed(a.get("strict")):
                        authored_kernel |= source == "authored"
                        continue
                    if (top in ("lenient", "audit", "strict") and len(parts) == 3 and parts[1] in MESSAGE_FIELDS
                            and parts[2] in ("bytes", "sha256")):
                        before = message(a[top][parts[1]], new=False)
                        after = message(b[top][parts[1]], new=True)
                        same_outcome = all(a.get(k) == b.get(k) for k in ("strict_success", "strict_failure_reason")) \
                            and a["lenient"].get("executable") == b["lenient"].get("executable") \
                            and a["lenient"].get("failure_category") == b["lenient"].get("failure_category")
                        if HEARTBEAT_MESSAGE in before and HEARTBEAT_MESSAGE in after and same_outcome:
                            item = {"root_id": flagged["root_id"], "branch": f"{source} {a['tactic']}",
                                    "field": f"{top}/{parts[1]}", "before": before[:300], "after": after[:300]}
                            if item not in accepted:
                                accepted.append(item)
                            continue
                    raise ValueError(f"unexplained difference at {flagged['root_id']}: {source} {a['tactic']} {diff}")
            for key in DERIVED_ROOT_KEYS:
                if old.get(key) != new.get(key) and not authored_kernel:
                    raise ValueError(f"unexplained difference at {flagged['root_id']}: {key}")
    return {"rows_reviewed": len(comparison["unexpected"]), "heartbeat_message_differences": accepted}


def check_panel_archive(source: str, explicit: str | None, inputs: dict[str, Any]) -> dict[str, Any]:
    spec = PANEL_RESULTS[source]
    candidates = [Path(explicit)] if explicit else [MZX_ROOT / "exports" / spec["name"], MZX_ROOT / spec["name"]]
    path = next((p for p in candidates if p.is_file()), None)
    if path is None:
        raise FileNotFoundError(f"{spec['name']} not found; pass --{source}-panel. Tried: {candidates}")
    prefix = spec["prefix"]
    with zipfile.ZipFile(path) as archive:
        protocol_bytes = archive.read(prefix + "frozen/protocol.json")
        protocol = json.loads(protocol_bytes.decode("utf-8"))
        audit = json.loads(archive.read(prefix + "audit/audit.json").decode("utf-8"))
        comparison = json.loads(archive.read(prefix + "comparison/fix1_comparison.json").decode("utf-8"))
        roots_sha = hashlib.sha256(archive.read(prefix + "frame/roots.json")).hexdigest()
    fix = protocol.get("fix") or {}
    first = spec["predecessor_protocol_sha256"]
    if source == "exp66" and inputs["exp66_protocol_sha256"] != first:
        raise ValueError("the inputs were not built from the first Exp66 root")
    if fix.get("predecessor_protocol_sha256") != first:
        raise ValueError(f"{path.name} is not the fix1 of the first {source} root")
    if fix.get("worker_sha256") != EXP65_LEAN_WORKER_SHA256:
        raise ValueError(f"{path.name} used another measurement program")
    if source == "exp65" and roots_sha != spec["frame_roots_sha256"]:
        raise ValueError(f"{path.name} has another Exp65 frame")
    if source == "exp66":
        first66_path = EXP66_ROOT / "frozen/protocol.json"
        if file_sha256(first66_path) != first:
            raise ValueError(f"the first Exp66 root is not at {EXP66_ROOT}")
        first66 = read_json(first66_path)
        if protocol.get("frame_files") != first66["frame_files"] or roots_sha != first66["frame_files"]["roots.json"]:
            raise ValueError(f"{path.name} has another Exp66 frame")
    review = None
    if audit.get("audit_passed") is not True or comparison.get("only_expected_differences") is not True:
        failed = sorted(k for k, v in (audit.get("checks") or {}).items() if v is not True)
        if failed != ["fix1_only_expected_differences"]:
            raise ValueError(f"the audit of {path.name} failed: {failed}")
        first_root = EXP65_ROOT if source == "exp65" else EXP66_ROOT
        if file_sha256(first_root / "frozen/protocol.json") != first:
            raise ValueError(f"the first {source} root is not at {first_root}")
        review = review_unexpected(path, prefix, first_root)
    return {"name": spec["name"], "prefix": prefix, "sha256": file_sha256(path),
            "protocol_sha256": hashlib.sha256(protocol_bytes).hexdigest(), "frame_roots_sha256": roots_sha,
            "audit_passed": audit.get("audit_passed"), "fix1_review": review}


def freeze(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    target = root / "frozen/protocol.json"
    if target.exists():
        raise FileExistsError(f"protocol already frozen: {target}")
    generation_protocol = read_json(root / "frozen/generation_protocol.json")
    assert_sealed(generation_protocol, "generation protocol")
    if generation_protocol["generation_locks"] != implementation_locks(GENERATION_FILES):
        raise ValueError("the generation code changed after the generation freeze")
    generation = read_json(root / "generation/formal/receipt.json")
    assert_sealed(generation, "formal generation receipt")
    if generation.get("generation_complete") is not True or \
            generation["generation_protocol_sha256"] != file_sha256(root / "frozen/generation_protocol.json"):
        raise ValueError("the formal generation is incomplete or did not run under the frozen protocol")
    candidates = read_json(root / "candidates/formal_receipt.json")
    assert_sealed(candidates, "formal candidates receipt")
    if candidates["candidates_sha256"] != file_sha256(root / "candidates/formal.jsonl"):
        raise ValueError("formal candidates changed after they were built")
    preparation = read_json(root / "environment/preparation.json")
    assert_sealed(preparation, "preparation receipt")
    if read_json(root / "preflight/preflight.json").get("preflight_passed") is not True:
        raise ValueError("preflight did not pass; do not freeze")
    if file_sha256(PACKAGE_ROOT / "Experiment65StrictWorker.lean") != EXP65_LEAN_WORKER_SHA256:
        raise ValueError("the measurement worker is not the Exp65 worker")
    inputs = read_json(root / "inputs/receipt.json")
    panel_results = {"exp65": check_panel_archive("exp65", args.exp65_panel, inputs),
                     "exp66": check_panel_archive("exp66", args.exp66_panel, inputs)}
    value = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION,
        "frozen_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "toolchain": TARGET_TOOLCHAIN, "measurement_worker_sha256": EXP65_LEAN_WORKER_SHA256,
        "implementation_locks": implementation_locks(),
        "frozen_files": {relative: file_sha256(root / relative) for relative in FROZEN_FILES},
        "candidate_totals": candidates["totals"],
        "repositories_verified": preparation["repositories_verified"],
        "strict_rule": STRICT_RULE, "analysis_plan": ANALYSIS_PLAN,
        "panel_results": panel_results,
        "resources": {
            "parallel_processes": args.jobs, "lean_process_timeout_seconds": args.lean_timeout,
            "chunk_size": CHUNK_SIZE, "heartbeats": "Lean default per branch, recorded in each row",
            "attempts_per_chunk": 1, "retry_after_interruption": False,
            "operational_retry": "one sequential retry, after the parallel pass, for a chunk whose Lean "
                                 "process was killed by a signal; timeouts and all other outcomes are final",
        },
    })
    atomic_json_dump(value, target)
    print(json.dumps({"protocol_sha256": file_sha256(target), "frozen_at_utc": value["frozen_at_utc"],
                      "candidate_totals": value["candidate_totals"],
                      "panel_reviews": {k: v["fix1_review"] for k, v in panel_results.items()}},
                     indent=2, ensure_ascii=False))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--jobs", type=int, default=DEFAULT_JOBS)
    parser.add_argument("--lean-timeout", type=int, default=DEFAULT_LEAN_TIMEOUT)
    parser.add_argument("--exp65-panel", help="default MZX/exports/" + PANEL_RESULTS["exp65"]["name"])
    parser.add_argument("--exp66-panel", help="default MZX/exports/" + PANEL_RESULTS["exp66"]["name"])
    return parser.parse_args()


if __name__ == "__main__":
    freeze(parse_args())
