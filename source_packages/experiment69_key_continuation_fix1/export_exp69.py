"""Export the audited Exp69 artifact root and its code as one archive with a manifest and a SHA-256 file.

The archive holds the frame, the replay, the generation, both stages (frozen design, inputs, claims,
rows, content store), the confirmation, the analyses, the audits and the logs. The result
archives of Exp65 to Exp67 are identified by name and SHA-256; the model weights by their file
hashes. Files ending in .tmp are left out. An existing export is never overwritten.
"""
from __future__ import annotations

import argparse
import json
import zipfile
from pathlib import Path

from experiment69_protocol import (
    ARTIFACT_ROOT, MZX_ROOT, PACKAGE_FILES, PACKAGE_ROOT, PROTOCOL_VERSION, VERSION, assert_sealed, file_sha256,
    read_json, seal,
)

NAME = "experiment69_key_continuation_fix1_results.zip"


def export(args: argparse.Namespace) -> dict:
    root = Path(args.artifact_root).resolve()
    audit = read_json(root / "audit/formal/summary.json")
    assert_sealed(audit, "Exp69 formal audit")
    if audit.get("audit_passed") is not True and not args.allow_failed_audit:
        raise ValueError("the Exp69 formal audit did not pass (--allow-failed-audit exports it marked as failed)")
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    archive = out_dir / NAME
    if archive.exists():
        raise FileExistsError(f"export already exists: {archive}")
    prefix = Path("artifacts/v69") / root.name
    files = sorted(p for p in root.rglob("*") if p.is_file() and not p.name.endswith(".tmp"))
    entries = [{"archive_member": str(prefix / p.relative_to(root)), "bytes": p.stat().st_size,
                "sha256": file_sha256(p)} for p in files]
    code = [{"archive_member": f"code/{PACKAGE_ROOT.name}/{name}", "bytes": (PACKAGE_ROOT / name).stat().st_size,
             "sha256": file_sha256(PACKAGE_ROOT / name)} for name in PACKAGE_FILES]
    manifest = seal({"version": VERSION, "protocol_version": PROTOCOL_VERSION,
                     "formal_audit_passed": audit.get("audit_passed") is True, "files": len(entries),
                     "entries": entries, "code": code})
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as z:
        for p, entry in zip(files, entries):
            z.write(p, entry["archive_member"])
        for name, entry in zip(PACKAGE_FILES, code):
            z.write(PACKAGE_ROOT / name, entry["archive_member"])
        z.writestr("EXP69_EXPORT_MANIFEST.json", json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    digest = file_sha256(archive)
    (out_dir / (NAME + ".sha256")).write_text(f"{digest}  {NAME}\n", encoding="utf-8")
    value = {"archive": str(archive), "bytes": archive.stat().st_size, "sha256": digest, "files": len(entries),
             "formal_audit_passed": audit.get("audit_passed") is True}
    print(json.dumps(value, indent=2))
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--out-dir", default=str(MZX_ROOT / "exports"))
    parser.add_argument("--allow-failed-audit", action="store_true")
    export(parser.parse_args())
