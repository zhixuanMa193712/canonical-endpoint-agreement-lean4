"""Compare every row of the fix1 root with the same row of the first root.

Version 2 of the measurement program differs from version 1 only in the kernel
check of closing proofs. A row of the fix1 root may therefore differ from the
first root's row only in

* the fields every row records about the program and the run (VOLATILE_ROW_KEYS);
* for a branch whose first-root check of a closing proof did not end with
  kernelOk true, the kernel fields of that run (KERNEL_RUN_KEYS) and the
  branch fields derived from the strict outcome (DERIVED_BRANCH_KEYS);
* the root fields derived from the authored branch (DERIVED_ROOT_KEYS), when
  the authored branch changed in that way.

Every other difference is reported as unexpected. The report also counts the
branches whose strict outcome changed, by the first root's kernel message, and
lists the roots that became strictly evaluable. It is written to
comparison/fix1_comparison.json in the fix1 root.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from experiment66_protocol import (
    ARTIFACT_ROOT, FIX, PREDECESSOR_ROOT, PROTOCOL_VERSION, VERSION, atomic_json_dump, file_sha256,
    read_json, safe_slug, seal,
)

VOLATILE_ROW_KEYS = {"record_sha256", "elapsed_seconds_descriptive", "lean_source_sha256", "worker_version",
                     "config_sha256", "process"}
OPERATIONAL_PROCESS_KEYS = ("returncode", "resource_limit_status")
KERNEL_RUN_KEYS = {"kernelChecked", "kernelOk", "kernel_error"}
DERIVED_BRANCH_KEYS = {"strict_success", "strict_failure_reason", "strict_changed"}
DERIVED_ROOT_KEYS = {"strict_authored_replay_ok", "strict_evaluable"}
MESSAGE_CLASSES = (
    ("declaration has metavariables", "declaration has metavariables"),
    ("is not a proposition", "type of theorem is not a proposition"),
    ("proof term has metavariables", "proof term has metavariables"),
    ("goal type has metavariables", "goal type has metavariables"),
)


def differences(old: Any, new: Any, path: str = "") -> list[str]:
    if type(old) is not type(new):
        return [path]
    if isinstance(old, dict):
        out: list[str] = []
        for key in sorted(set(old) | set(new)):
            if key not in old or key not in new:
                out.append(f"{path}/{key}")
            else:
                out.extend(differences(old[key], new[key], f"{path}/{key}"))
        return out
    if isinstance(old, list):
        if len(old) != len(new):
            return [f"{path}#length"]
        out = []
        for i, (a, b) in enumerate(zip(old, new)):
            out.extend(differences(a, b, f"{path}[{i}]"))
        return out
    return [] if old == new else [path]


def kernel_check_failed(run: dict[str, Any] | None) -> bool:
    """A closing proof whose kernel check did not end with kernelOk true."""
    return bool(run) and run.get("goalCount") == 0 and run.get("kernelOk") is not True


def message_class(root: Path, ref: dict[str, Any] | None) -> str | None:
    if not ref:
        return None
    sha = ref["sha256"]
    path = root / "content_store/diagnostic" / sha[:2] / f"{sha}.txt"
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    for pattern, label in MESSAGE_CLASSES:
        if pattern in text:
            return label
    return "other kernel message"


def compare_branch(old: dict[str, Any], new: dict[str, Any]) -> tuple[str, list[str]]:
    """'same', 'kernel' (only the allowed kernel differences) or 'unexpected'."""
    paths = differences(old, new)
    if not paths:
        return "same", []
    bad = []
    for path in paths:
        parts = path.strip("/").split("/")
        top = parts[0].split("[")[0].split("#")[0]
        if top in ("strict", "audit") and len(parts) > 1 and parts[1] in KERNEL_RUN_KEYS:
            if not kernel_check_failed(old.get(top)):
                bad.append(path)
        elif top in DERIVED_BRANCH_KEYS:
            if not kernel_check_failed(old.get("strict")):
                bad.append(path)
        else:
            bad.append(path)
    return ("unexpected", bad) if bad else ("kernel", paths)


def compare(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    first = Path(args.predecessor_root).resolve()
    if file_sha256(first / "frozen/protocol.json") != FIX["predecessor_protocol_sha256"]:
        raise ValueError("not the first root of this experiment")
    protocol = read_json(root / "frozen/protocol.json")
    if (protocol.get("fix") or {}).get("predecessor_protocol_sha256") != FIX["predecessor_protocol_sha256"]:
        raise ValueError("the fix1 root was not frozen as fix1 of the first root")
    frame_identical = file_sha256(root / "frame/roots.json") == file_sha256(first / "frame/roots.json")
    roots = read_json(root / "frame/roots.json")
    missing, unexpected = [], []
    kinds: Counter = Counter()
    transitions: Counter = Counter()
    newly, lost = [], []
    for r in roots:
        tail = Path("execution/rows") / r["frame"] / safe_slug(r["slug"]) / f"{r['rid']}.json"
        if not (root / tail).is_file() or not (first / tail).is_file():
            missing.append(r["root_id"])
            continue
        old, new = read_json(first / tail), read_json(root / tail)
        bad: list[str] = []
        for key in sorted(set(old) | set(new)):
            if key in VOLATILE_ROW_KEYS or key in ("authored", "branches") or key in DERIVED_ROOT_KEYS:
                continue
            if old.get(key) != new.get(key):
                bad.append(key)
        for key in OPERATIONAL_PROCESS_KEYS:
            if (old.get("process") or {}).get(key) != (new.get("process") or {}).get(key):
                bad.append(f"process/{key}")
        pairs = []
        if old.get("authored") or new.get("authored"):
            pairs.append(("authored", old.get("authored"), new.get("authored")))
        old_b, new_b = old.get("branches") or [], new.get("branches") or []
        if len(old_b) != len(new_b):
            bad.append("branches#length")
        pairs += [("candidate", a, b) for a, b in zip(old_b, new_b)]
        authored_kind = "same"
        changed = False
        for source, a, b in pairs:
            if a is None or b is None or a.get("tactic") != b.get("tactic"):
                bad.append(f"{source}: branch identity")
                continue
            kind, paths = compare_branch(a, b)
            if source == "authored":
                authored_kind = kind
            if kind == "unexpected":
                bad.extend(f"{source} {a['tactic']}: {p}" for p in paths[:10])
            elif kind == "kernel":
                changed = True
                if a["strict_success"] != b["strict_success"] or kernel_check_failed(a["strict"]):
                    before = message_class(first, a["strict"].get("kernel_error")) or "no kernel message"
                    after = "strict success" if b["strict_success"] else (
                        message_class(root, b["strict"].get("kernel_error")) or b.get("strict_failure_reason"))
                    transitions[f"{source}: {before} -> {after}"] += 1
                else:
                    transitions[f"{source}: kernel fields of the audit run only"] += 1
        for key in DERIVED_ROOT_KEYS:
            if old.get(key) != new.get(key) and authored_kind != "kernel":
                bad.append(key)
        if old.get("strict_evaluable") is not True and new.get("strict_evaluable") is True:
            newly.append(r["root_id"])
        if old.get("strict_evaluable") is True and new.get("strict_evaluable") is not True:
            lost.append(r["root_id"])
        if bad:
            kinds["unexpected"] += 1
            unexpected.append({"root_id": r["root_id"], "differences": bad[:20]})
        else:
            kinds["kernel_only" if changed else "identical"] += 1
    value = seal({
        "version": VERSION,
        "protocol_version": PROTOCOL_VERSION,
        "fix": FIX,
        "fix1_root": str(root),
        "predecessor_root": str(first),
        "fix1_protocol_sha256": file_sha256(root / "frozen/protocol.json"),
        "predecessor_protocol_sha256": file_sha256(first / "frozen/protocol.json"),
        "frame_identical": frame_identical,
        "roots": len(roots),
        "rows_missing": missing,
        "rows_identical": kinds["identical"],
        "rows_with_kernel_changes_only": kinds["kernel_only"],
        "rows_with_unexpected_differences": kinds["unexpected"],
        "unexpected": unexpected[:200],
        "branch_transitions": dict(sorted(transitions.items())),
        "roots_newly_strictly_evaluable": newly,
        "roots_no_longer_strictly_evaluable": lost,
        "only_expected_differences": frame_identical and not missing and not unexpected,
    })
    atomic_json_dump(value, root / "comparison/fix1_comparison.json")
    print(json.dumps({k: value[k] for k in (
        "frame_identical", "roots", "rows_identical", "rows_with_kernel_changes_only",
        "rows_with_unexpected_differences", "branch_transitions", "only_expected_differences")}
        | {"rows_missing": len(missing), "roots_newly_strictly_evaluable": len(newly),
           "roots_no_longer_strictly_evaluable": len(lost)}, indent=2, ensure_ascii=False))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--predecessor-root", default=str(PREDECESSOR_ROOT))
    return parser.parse_args()


if __name__ == "__main__":
    compare(parse_args())
