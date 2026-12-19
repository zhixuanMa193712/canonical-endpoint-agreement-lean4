"""Export the audited Exp72 artifact root and its code as one archive with a manifest and a SHA-256 file.

The archive holds the frame (the ranked candidates), the qualification
(inputs, claims, receipts, targets, summary), the pilot and the formal stage
(frozen design, generator start receipts, proposal files, inputs, claims,
receipts, recompiled files and Lean outputs, analysis, audit) and the logs. The
generator's socket is left out. The Exp70 REPL build
is identified by the SHA-256 of its receipt, the model by the SHA-256 of its
files, the mathlib4 checkout by commit and the benchmark by SHA-256. Files
ending in .tmp are left out. An existing export is never overwritten.

Correction fix1 (see experiment72_fix1.py). The export takes the fix1 root (with
its receipt) and holds the code of the fix1 package.
"""
from __future__ import annotations

import argparse
import json
import zipfile
from pathlib import Path

from experiment72_fix1 import EXPORT_NAME, FIX1_PACKAGE_FILES, FIX1_ROOT, lock_mode
from experiment72_protocol import (
    ARTIFACT_ROOT, MZX_ROOT, PACKAGE_ROOT, PROTOCOL_VERSION, VERSION, assert_sealed, file_sha256, read_json, seal,
)

NAME = EXPORT_NAME


def export(args: argparse.Namespace) -> dict:
    root = Path(args.artifact_root).resolve()
    lock_mode(root, "formal", deep=False)
    audit = read_json(root / "formal/audit/summary.json")
    assert_sealed(audit, "Exp72 formal audit")
    if audit.get("audit_passed") is not True and not args.allow_failed_audit:
        raise ValueError("the Exp72 formal audit did not pass (--allow-failed-audit exports it marked as failed)")
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    archive = out_dir / NAME
    if archive.exists():
        raise FileExistsError(f"export already exists: {archive}")
    prefix = Path("artifacts/v72") / root.name
    files = sorted(p for p in root.rglob("*") if p.is_file() and not p.name.endswith(".tmp")
                   and p.name != "gen.sock")
    entries = [{"archive_member": str(prefix / p.relative_to(root)), "bytes": p.stat().st_size,
                "sha256": file_sha256(p)} for p in files]
    code = [{"archive_member": f"code/{PACKAGE_ROOT.name}/{name}", "bytes": (PACKAGE_ROOT / name).stat().st_size,
             "sha256": file_sha256(PACKAGE_ROOT / name)} for name in FIX1_PACKAGE_FILES]
    manifest = seal({"version": VERSION, "protocol_version": PROTOCOL_VERSION,
                     "formal_audit_passed": audit.get("audit_passed") is True,
                     "formal_audit_sha256": file_sha256(root / "formal/audit/summary.json"),
                     "files": len(entries), "entries": entries, "code": code})
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as z:
        for p, entry in zip(files, entries):
            z.write(p, entry["archive_member"])
        for name, entry in zip(FIX1_PACKAGE_FILES, code):
            z.write(PACKAGE_ROOT / name, entry["archive_member"])
        z.writestr("EXP72_EXPORT_MANIFEST.json", json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    sha = file_sha256(archive)
    (out_dir / (NAME + ".sha256")).write_text(f"{sha}  {NAME}\n", encoding="utf-8")
    value = {"archive": str(archive), "bytes": archive.stat().st_size, "sha256": sha, "files": len(entries),
             "formal_audit_passed": audit.get("audit_passed") is True}
    print(json.dumps(value, indent=2))
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(FIX1_ROOT if FIX1_ROOT.exists() else ARTIFACT_ROOT))
    parser.add_argument("--out-dir", default=str(MZX_ROOT / "exports"))
    parser.add_argument("--allow-failed-audit", action="store_true")
    export(parser.parse_args())
