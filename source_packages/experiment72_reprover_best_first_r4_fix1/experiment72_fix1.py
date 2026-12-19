"""Correction fix1 of Exp72 r4: what changed, where the fix1 root lives, and its checks.

The defect. The formal audit failed on two checks, both in the audit code.
- Its replay did not accept a search that stopped because Lean crashed on a
  tactic. The worker records that tactic as a transition of kind
  operational_exception and stops, as designed; the replay called it an
  unexpected result (5 searches).
- Its recount of the policy totals took the counters of replayed searches only.
  Three searches stopped when a fresh session after a restart gave another
  initial key (session_replay_mismatch); they keep no initial state, so they
  cannot be replayed, but the analysis counts their merges and cycle rejections
  from the receipts. The totals differed by those three searches.

The fix. The replay accepts an operational_exception (or unexpected_result) as
the last transition of the last expansion of a search whose receipt stops with
operational_failure_during_tactic, and stops there. The recount adds the
receipt counters of the searches that cannot be replayed, and lists them. The
analysis also reports the two supplementary coverage analyses written into the
plan on 2026-11-23, at root 187 of 640, beside the frozen decision, which
stands. Every file that generated, froze, ran or recompiled anything is byte
for byte the frozen one; this module checks that before anything is read.

The first root is only read. make_fix1_root_exp72.py copies it, except the
formal analysis and audit, into the fix1 root and records every copied file
with its SHA-256 in fix/fix1_receipt.json.

A root frozen by this package itself (as in the fake pipeline) passes the
frozen locks directly and needs no receipt.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Mapping

import experiment72_protocol as p

PREDECESSOR_ROOT = p.ARTIFACT_ROOT
FIX1_ROOT = Path(os.environ.get(
    "EXP72_FIX1_ROOT", PREDECESSOR_ROOT.with_name(PREDECESSOR_ROOT.name + "_fix1"))).resolve()

# The files this correction changes, with their SHA-256 in the frozen r4 package
# (experiment72_reprover_best_first_r4.zip, SHA-256 92493c5b...). No other frozen file changes.
CHANGED_FILES = {
    "analyze_exp72.py": "458826de06c250a200f9993f39e880b50eaf4d44ff920db442cac9521f4a8fa3",
    "audit_exp72.py": "a93514638864283c6c543883dc68b56fbf745f1b094f495f5d46ef03f48315a1",
    "export_exp72.py": "5b5c70bfc6706124fbf68c208a85dbc1f1e90a039b0232bb467c150ca154a6fb",
    "tests/test_exp72_static.py": "cb15364d99388930d4987a6f3014540196a077702e2edda006ecdc46a404b9e9",
    "tests/fake_pipeline/harness.py": "d484d1c37ed71ffdcee0d05b35ad704954022c6bedda2085cdeab6ab2ded94e1",
    "tests/fake_pipeline/lib/lean_dojo/interaction/dojo.py":
        "a997b40ad95948c1086b76b46711436c37c0effa408500ea439521b6d8df5e06",
    "README_SERVER.md": "a0896e9c563d281a74293b3302a3a5a69df44a8a80ed1a7c09ceda91ba3f8624",
}
NEW_FILES = ("experiment72_fix1.py", "make_fix1_root_exp72.py")
FIX1_PACKAGE_FILES = tuple(p.PACKAGE_FILES) + NEW_FILES
# Not copied from the first root: what the fix1 package writes again.
NOT_COPIED = ("formal/analysis", "formal/audit", "fix")
EXPORT_NAME = "experiment72_reprover_best_first_r4_fix1_results.zip"

FIX = {
    "suffix": "fix1",
    "predecessor_package_sha256": "92493c5b13786e846623401247d5035d9b4b281996c3ba252a1704a4f31adb22",
    "defect": ("the audit replay rejected searches that stopped on a Lean crash during a tactic, and the audit "
               "recount of the policy totals left out the counters of searches that cannot be replayed"),
    "change": ("the replay accepts a crash as the last transition of a search that stopped for it; the recount "
               "adds the receipt counters of unreplayable searches and lists them; the analysis adds the two "
               "supplementary coverage analyses written on 2026-11-23 beside the frozen decision"),
    "supplementary_analyses_written": "2026-11-23, at root 187 of 640, in the plan document",
    "changed_files": dict(CHANGED_FILES),
    "new_files": list(NEW_FILES),
    "execution_unchanged": True,
}


def check_frozen_locks(design: Mapping[str, Any]) -> None:
    """The design was frozen with the r4 package, and only the changed files differ now."""
    locks = list(design.get("implementation_locks", []))
    if [lock.get("path") for lock in locks] != list(p.PACKAGE_FILES):
        raise ValueError("the frozen design does not list the files of the Exp72 r4 package")
    current = {lock["path"]: lock for lock in p.implementation_locks()}
    for lock in locks:
        name = lock["path"]
        if name in CHANGED_FILES:
            if lock.get("sha256") != CHANGED_FILES[name]:
                raise ValueError(f"the first root was not frozen with the package this fix corrects: {name}")
        elif lock.get("sha256") != current[name]["sha256"]:
            raise ValueError(f"a frozen file of the execution differs from the frozen one: {name}")


def fix1_locks() -> list[dict[str, Any]]:
    return [{"path": n, "bytes": (p.PACKAGE_ROOT / n).stat().st_size, "sha256": p.file_sha256(p.PACKAGE_ROOT / n)}
            for n in FIX1_PACKAGE_FILES]


def copies_changed(root: Path, receipt: Mapping[str, Any], other: Path | None = None) -> list[str]:
    """The copied files whose SHA-256 differs in ``root`` (or, with ``other``, in that root)."""
    base = other if other is not None else root
    bad = []
    for entry in receipt["copied"]:
        path = base / entry["path"]
        if not path.is_file() or p.file_sha256(path) != entry["sha256"]:
            bad.append(entry["path"])
    return bad


def check_fix1_root(root: Path, deep: bool = True) -> dict[str, Any]:
    """The frozen locks, the fix1 code locks and (deep) every copied file of the fix1 root."""
    for stage in ("pilot", "formal"):
        design = p.read_json(root / stage / "frozen/design.json")
        p.assert_sealed(design, f"Exp72 {stage} design")
        check_frozen_locks(design)
    receipt_path = root / "fix/fix1_receipt.json"
    if not receipt_path.is_file():
        raise FileNotFoundError(f"not a fix1 root (no fix/fix1_receipt.json): {root}")
    receipt = p.read_json(receipt_path)
    p.assert_sealed(receipt, "Exp72 fix1 receipt")
    if receipt["fix"] != FIX:
        raise ValueError("the fix1 receipt was made by a different package")
    if receipt["fix1_locks"] != fix1_locks():
        raise ValueError("the fix1 code changed after the fix1 root was made")
    if receipt["predecessor_formal_design_sha256"] != p.file_sha256(root / "formal/frozen/design.json"):
        raise ValueError("the formal design of the fix1 root is not the copied one")
    if deep:
        bad = copies_changed(root, receipt)
        if bad:
            raise ValueError(f"{len(bad)} copied files changed in the fix1 root, e.g. {bad[:3]}")
    return receipt


def lock_mode(root: Path, stage: str, deep: bool = True) -> dict[str, Any] | None:
    """None for a root frozen with this package itself; the fix1 receipt for a fix1 root of the r4 run.

    A root of the r4 run that is not a fix1 root is refused, and a fix1 root is only analysed for the formal stage
    (its pilot analysis and audit are the copied ones).
    """
    design = p.read_json(root / stage / "frozen/design.json")
    p.assert_sealed(design, f"Exp72 {stage} design")
    try:
        p.validate_implementation_locks(design["implementation_locks"])
        own = True
    except ValueError:
        own = False
    if own and not (root / "fix/fix1_receipt.json").is_file():
        return None
    if stage != "formal":
        raise ValueError("on a fix1 root only the formal stage is analysed and audited again")
    return check_fix1_root(root, deep)
