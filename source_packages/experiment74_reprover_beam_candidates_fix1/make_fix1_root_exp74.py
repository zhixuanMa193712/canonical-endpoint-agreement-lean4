"""Create the Exp74 fix1 root from the frozen and executed first root.

The first root is only read. Every regular file in it, except the directories
and files in NOT_COPIED, is copied byte for byte and listed with its SHA-256 in
fix/fix1_receipt.json. The new root is assembled under a temporary name and
renamed at the end, so an interrupted copy leaves no half-made root. Nothing is
executed again; the analysis, the audit and the export then run on the new root.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
from pathlib import Path
from typing import Any

import experiment74_protocol as p
from experiment74_fix1 import FIX, FIX1_ROOT, NOT_COPIED, PREDECESSOR_ROOT, check_frozen_locks, fix1_locks


def make(args: argparse.Namespace) -> dict[str, Any]:
    source = Path(args.predecessor_root).resolve()
    target = Path(args.artifact_root).resolve()
    if target == source:
        raise ValueError("the fix1 root must differ from the first root")
    if target.exists():
        raise FileExistsError(f"fix1 root already exists: {target}")
    protocol_path = source / "frozen/protocol.json"
    protocol = p.read_json(protocol_path)
    p.assert_sealed(protocol, "first-root protocol")
    check_frozen_locks(protocol)
    summary = p.read_json(source / "execution/summary.json")
    p.assert_sealed(summary, "first-root execution summary")
    if summary.get("execution_complete") is not True or summary.get("protocol_sha256") != p.file_sha256(protocol_path):
        raise ValueError("the first root has not finished executing under its protocol")
    files, skipped, links = [], [], []
    for path in sorted(source.rglob("*")):
        relative = path.relative_to(source)
        if relative.parts[0] in NOT_COPIED:
            if path.is_file():
                skipped.append(str(relative))
            continue
        if path.is_symlink():
            links.append(str(relative))
        elif path.is_file():
            files.append(path)
    total = sum(f.stat().st_size for f in files)
    free = shutil.disk_usage(target.parent if target.parent.exists() else source.parent).free
    if free < total + (5 << 30):
        raise OSError(f"not enough free space: the copy needs {total / 2**30:.1f} GB plus 5 GB, "
                      f"{free / 2**30:.1f} GB free")
    print(json.dumps({"copying_files": len(files), "gigabytes": round(total / 2**30, 2),
                      "not_copied": skipped, "symlinks_not_copied": links}, indent=1), flush=True)
    staging = target.with_name(target.name + ".partial")
    if staging.exists():
        shutil.rmtree(staging)
    copied = []
    for n, path in enumerate(files, 1):
        relative = path.relative_to(source)
        destination = staging / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, destination)
        sha = p.file_sha256(path)
        if p.file_sha256(destination) != sha:
            raise OSError(f"copy differs: {relative}")
        copied.append({"path": str(relative), "bytes": path.stat().st_size, "sha256": sha})
        if n % 5000 == 0:
            print(f"copied {n} of {len(files)}", flush=True)
    receipt = p.seal({
        "version": 1,
        "protocol_version": p.PROTOCOL_VERSION,
        "created_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "fix": FIX,
        "fix1_locks": fix1_locks(),
        "predecessor_root": str(source),
        "predecessor_protocol_sha256": p.file_sha256(protocol_path),
        "predecessor_execution_summary_sha256": p.file_sha256(source / "execution/summary.json"),
        "predecessor_execution": {k: summary.get(k) for k in ("execution_complete", "remaining")},
        "not_copied": skipped,
        "symlinks_not_copied": links,
        "copied": copied,
    })
    p.atomic_json_dump(receipt, staging / "fix/fix1_receipt.json")
    staging.rename(target)
    print(json.dumps({"fix1_root": str(target), "files_copied": len(copied),
                      "predecessor_protocol_sha256": receipt["predecessor_protocol_sha256"],
                      "next_step": "analyze_exp74.py"}, indent=2))
    return receipt


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--predecessor-root", default=str(PREDECESSOR_ROOT))
    parser.add_argument("--artifact-root", default=str(FIX1_ROOT))
    return parser.parse_args()


if __name__ == "__main__":
    make(parse_args())
