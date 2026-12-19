"""Export the Exp65 artifact root into one archive with a manifest and SHA-256 file.

Checkouts, build products and caches are not exported; they are rebuilt from
the pinned commits. The source snapshots of the 36 repositories go into a
separate archive, because their third-party licences decide whether they may be
published with the results.
"""
from __future__ import annotations

import argparse
import json
import zipfile
from pathlib import Path

from experiment65_protocol import (
    ARTIFACT_ROOT, MZX_ROOT, PACKAGE_ROOT, PACKAGE_FILES, PROTOCOL_VERSION, atomic_json_dump,
    file_sha256, read_json,
)

INCLUDED = ("fix", "frame", "frozen", "environment", "preflight", "execution", "comparison", "analysis",
            "audit", "content_store", "generated", "logs")


def export(args: argparse.Namespace) -> Path:
    root = Path(args.artifact_root).resolve()
    audit = read_json(root / "audit/audit.json")
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    # experiment65_strict_reexecution_fix1_results.zip for the fix1 root; the first export is never touched.
    archive = out_dir / f"experiment65_{root.name}_results.zip"
    if archive.exists():
        raise FileExistsError(f"export already exists: {archive}")
    files = sorted(p for d in INCLUDED if (root / d).exists() for p in (root / d).rglob("*") if p.is_file())
    manifest = [{"path": str(p.relative_to(root.parent.parent.parent)), "bytes": p.stat().st_size,
                 "sha256": file_sha256(p)} for p in files]
    code = [{"path": f"code/{name}", "bytes": (PACKAGE_ROOT / name).stat().st_size,
             "sha256": file_sha256(PACKAGE_ROOT / name)} for name in PACKAGE_FILES]
    atomic_json_dump({"protocol_version": PROTOCOL_VERSION, "audit_passed": audit.get("audit_passed"),
                      "files": manifest, "code": code}, root / "EXPORT_MANIFEST.json")
    base = root.parent.parent.parent
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as z:
        for p in files:
            z.write(p, str(p.relative_to(base)))
        z.write(root / "EXPORT_MANIFEST.json", str((root / "EXPORT_MANIFEST.json").relative_to(base)))
        for name in PACKAGE_FILES:
            z.write(PACKAGE_ROOT / name, f"code/{PACKAGE_ROOT.name}/{name}")
    sha = file_sha256(archive)
    (archive.parent / (archive.name + ".sha256")).write_text(f"{sha}  {archive.name}\n", encoding="utf-8")
    sources = sorted((root / "sources").glob("*.tar.gz")) if (root / "sources").is_dir() else []
    if sources:
        snapshot = out_dir / "experiment65_source_snapshots.zip"
        if snapshot.exists():
            raise FileExistsError(f"export already exists: {snapshot}")
        with zipfile.ZipFile(snapshot, "w", compression=zipfile.ZIP_STORED) as z:
            for p in sources:
                z.write(p, f"experiment65_source_snapshots/{p.name}")
        snapshot_sha = file_sha256(snapshot)
        (out_dir / (snapshot.name + ".sha256")).write_text(f"{snapshot_sha}  {snapshot.name}\n",
                                                          encoding="utf-8")
        print(json.dumps({"source_snapshots": str(snapshot), "sha256": snapshot_sha,
                          "repositories": len(sources)}, indent=2))
    print(json.dumps({"archive": str(archive), "sha256": sha, "files": len(files),
                      "audit_passed": audit.get("audit_passed")}, indent=2))
    return archive


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--out-dir", default=str(MZX_ROOT / "exports"))
    return parser.parse_args()


if __name__ == "__main__":
    export(parse_args())
