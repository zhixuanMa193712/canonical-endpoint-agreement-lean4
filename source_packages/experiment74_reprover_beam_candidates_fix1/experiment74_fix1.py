"""Correction fix1 of Exp74: what changed, where the fix1 root lives, and its checks.

The defect. The frozen analysis read ``initial_endpoint`` from every chunk row.
A row written after a failed Lean process, or after the target was not found,
has no such field, so the analysis stopped with a KeyError before it wrote
anything. Such rows are not eligible under either success rule, and the audit
already skipped them.

The fix. The analysis reads ``initial_endpoint`` only where a row has it, so no
eligible root changes. The audit and the export take the fix1 root and the
lock check below. Every file that generated, froze or executed anything is
byte for byte the frozen one, and this module checks that before anything is
read.

The first root is only read. ``make_fix1_root_exp74.py`` copies it, except its
analysis and audit, into the fix1 root and records every copied file with its
SHA-256 in ``fix/fix1_receipt.json``.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Mapping

import experiment74_protocol as p

PREDECESSOR_ROOT = p.ARTIFACT_ROOT
FIX1_ROOT = Path(os.environ.get(
    "EXP74_FIX1_ROOT", PREDECESSOR_ROOT.with_name(PREDECESSOR_ROOT.name + "_fix1"))).resolve()

# The files this correction changes, with their SHA-256 in the frozen first package
# (experiment74_reprover_beam_candidates.zip, SHA-256 17b2d610...). No other frozen file changes.
CHANGED_FILES = {
    "analyze_exp74.py": "378fefa3ecca539bdd347976e87c4bbc0707796d6553ec54509b02ba324f90e9",
    "audit_exp74.py": "1b2abeeb80ae8923251379bde3c76ac920540ab838928ba8476f6325f1e97cef",
    "export_exp74.py": "56861476b367dfd08d0c175fa64f8c60602599185ed9e8babf165901b271baf3",
    "tests/test_exp74_static.py": "cdede79b3d3709b05862eebdfcd804aeb449c26e449f92f2628aaa05f32bffe6",
    "README_SERVER.md": "2a49288c28e87e39734ea19d5d09c9b43e4ed28bee0cb08b5c5b27a5e009f034",
}
NEW_FILES = ("experiment74_fix1.py", "make_fix1_root_exp74.py")
FIX1_PACKAGE_FILES = tuple(p.PACKAGE_FILES) + NEW_FILES
# Not copied from the first root: what the fix1 package writes again.
NOT_COPIED = ("analysis", "audit", "fix", "EXPORT_MANIFEST.json")
EXPORT_NAME = "experiment74_reprover_beam_candidates_fix1_results.zip"

FIX = {
    "suffix": "fix1",
    "predecessor_package_sha256": "17b2d610bbfdf439f9a909f93fef804d5229f34a06f46fe96dd10b25149ac339",
    "defect": ("analyze_exp74.py read initial_endpoint from every chunk row; rows of a failed Lean "
               "process or of a target not found have no such field, and the analysis stopped "
               "with a KeyError before writing anything"),
    "change": ("the analysis reads initial_endpoint only where a row has it; such rows were already "
               "ineligible under both rules, so no eligible root changes; the audit and the export "
               "use the fix1 root and its lock check"),
    "changed_files": dict(CHANGED_FILES),
    "new_files": list(NEW_FILES),
    "execution_unchanged": True,
}


def check_frozen_locks(protocol: Mapping[str, Any]) -> None:
    """The first root was frozen with the first package, and only the changed files differ now."""
    locks = list(protocol.get("implementation_locks", []))
    if [lock.get("path") for lock in locks] != list(p.PACKAGE_FILES):
        raise ValueError("the frozen protocol does not list the files of the Exp74 package")
    current = {lock["path"]: lock for lock in p.implementation_locks()}
    for lock in locks:
        name = lock["path"]
        if name in CHANGED_FILES:
            if lock.get("sha256") != CHANGED_FILES[name]:
                raise ValueError(f"the first root was not frozen with the package this fix corrects: {name}")
        elif lock != current[name]:
            raise ValueError(f"a frozen file of the execution differs from the frozen one: {name}")


def fix1_locks() -> list[dict[str, Any]]:
    return p.implementation_locks(FIX1_PACKAGE_FILES)


def copies_unchanged(root: Path, receipt: Mapping[str, Any], other: Path | None = None) -> list[str]:
    """The copied files whose SHA-256 differs in ``root`` (or, with ``other``, in that root)."""
    base = other if other is not None else root
    bad = []
    for entry in receipt["copied"]:
        path = base / entry["path"]
        if not path.is_file() or p.file_sha256(path) != entry["sha256"]:
            bad.append(entry["path"])
    return bad


def check_fix1_root(root: Path, deep: bool = True) -> dict[str, Any]:
    """The frozen locks, the fix1 code locks, and (deep) every copied file of the fix1 root."""
    protocol_path = root / "frozen/protocol.json"
    protocol = p.read_json(protocol_path)
    p.assert_sealed(protocol, "Exp74 protocol")
    check_frozen_locks(protocol)
    receipt_path = root / "fix/fix1_receipt.json"
    if not receipt_path.is_file():
        raise FileNotFoundError(f"not a fix1 root (no fix/fix1_receipt.json): {root}")
    receipt = p.read_json(receipt_path)
    p.assert_sealed(receipt, "fix1 receipt")
    if receipt["fix"] != FIX:
        raise ValueError("the fix1 receipt was made by a different package")
    if receipt["fix1_locks"] != fix1_locks():
        raise ValueError("the fix1 code changed after the fix1 root was made")
    if receipt["predecessor_protocol_sha256"] != p.file_sha256(protocol_path):
        raise ValueError("the protocol of the fix1 root is not the copied one")
    if deep:
        bad = copies_unchanged(root, receipt)
        if bad:
            raise ValueError(f"{len(bad)} copied files changed in the fix1 root, e.g. {bad[:3]}")
    return receipt
