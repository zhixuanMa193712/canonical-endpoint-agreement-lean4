"""Create the fix1 artifact root from the frozen and executed first root.

The first root is only read. The directories in COPIED_FROM_PREDECESSOR (the
frame and the environment records) are copied byte for byte and listed with
their SHA-256 in fix/fix1_receipt.json. The preflight, the freeze and the
execution are then done again in the new root, with version 2 of the
measurement program. The new root is assembled under a temporary name and
renamed at the end, so an interrupted copy leaves no half-made root.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
from pathlib import Path
from typing import Any

from experiment65_protocol import (
    ARTIFACT_ROOT, COPIED_FROM_PREDECESSOR, FIX, PREDECESSOR_ROOT, PROTOCOL_VERSION, VERSION,
    assert_sealed, atomic_json_dump, file_sha256, read_json, seal,
)


def make(args: argparse.Namespace) -> dict[str, Any]:
    source = Path(args.predecessor_root).resolve()
    target = Path(args.artifact_root).resolve()
    if target == source:
        raise ValueError("the fix1 root must differ from the first root")
    if target.exists():
        raise FileExistsError(f"fix1 root already exists: {target}")
    protocol = source / "frozen/protocol.json"
    if file_sha256(protocol) != FIX["predecessor_protocol_sha256"]:
        raise ValueError(f"not the frozen first root of this experiment: {protocol}")
    assert_sealed(read_json(protocol), "first-root protocol")
    summary = read_json(source / "execution/summary.json")
    if summary.get("execution_complete") is not True:
        raise ValueError("the first root has not finished executing")
    staging = target.with_name(target.name + ".partial")
    if staging.exists():
        shutil.rmtree(staging)
    copied = []
    for directory in COPIED_FROM_PREDECESSOR:
        base = source / directory
        if not base.is_dir():
            raise FileNotFoundError(base)
        for path in sorted(p for p in base.rglob("*") if p.is_file()):
            relative = path.relative_to(source)
            destination = staging / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, destination)
            sha = file_sha256(path)
            if file_sha256(destination) != sha:
                raise OSError(f"copy differs: {relative}")
            copied.append({"path": str(relative), "bytes": path.stat().st_size, "sha256": sha})
    receipt = seal({
        "version": VERSION,
        "protocol_version": PROTOCOL_VERSION,
        "created_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "fix": FIX,
        "predecessor_root": str(source),
        "predecessor_protocol_sha256": file_sha256(protocol),
        "predecessor_execution_summary_sha256": file_sha256(source / "execution/summary.json"),
        "copied_directories": list(COPIED_FROM_PREDECESSOR),
        "copied": copied,
    })
    atomic_json_dump(receipt, staging / "fix/fix1_receipt.json")
    staging.rename(target)
    print(json.dumps({"fix1_root": str(target), "files_copied": len(copied),
                      "predecessor_protocol_sha256": receipt["predecessor_protocol_sha256"]}, indent=2))
    return receipt


def check_fix1_receipt(root: Path) -> dict[str, Any]:
    """Used by the freeze: the copies are unchanged and still equal to the first root."""
    receipt = read_json(root / "fix/fix1_receipt.json")
    assert_sealed(receipt, "fix1 receipt")
    if receipt["fix"] != FIX:
        raise ValueError("the fix1 receipt was made by a different package")
    source = Path(receipt["predecessor_root"])
    if file_sha256(source / "frozen/protocol.json") != FIX["predecessor_protocol_sha256"]:
        raise ValueError("the first root's protocol changed")
    for entry in receipt["copied"]:
        if file_sha256(root / entry["path"]) != entry["sha256"]:
            raise ValueError(f"copied file changed in the fix1 root: {entry['path']}")
        if file_sha256(source / entry["path"]) != entry["sha256"]:
            raise ValueError(f"file changed in the first root: {entry['path']}")
    return receipt


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--predecessor-root", default=str(PREDECESSOR_ROOT))
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    return parser.parse_args()


if __name__ == "__main__":
    make(parse_args())
