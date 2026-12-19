"""Export the Exp74 artifact root into one archive with a manifest and SHA-256 file.

Checkouts, build products, caches and model weights are not exported; the
weights are identified by repository, revision and the SHA-256 of every file
in frozen/generation_protocol.json. The archive holds the inputs, every beam
output and its score, the candidates, the protocols, the execution rows, the
analysis, the audit and the content store.

Correction fix1 (see experiment74_fix1.py). The export takes the fix1 root,
adds its receipt, and holds the code of the fix1 package.
"""
from __future__ import annotations

import argparse
import json
import zipfile
from pathlib import Path

from experiment74_fix1 import EXPORT_NAME, FIX1_PACKAGE_FILES, FIX1_ROOT, check_fix1_root
from experiment74_protocol import (
    MZX_ROOT, PACKAGE_ROOT, PROTOCOL_VERSION, atomic_json_dump, file_sha256, read_json,
)

INCLUDED = ("inputs", "generation", "candidates", "frozen", "environment", "preflight",
            "execution", "analysis", "audit", "content_store", "generated", "logs", "fix")


def export(args: argparse.Namespace) -> Path:
    root = Path(args.artifact_root).resolve()
    check_fix1_root(root, deep=False)
    audit = read_json(root / "audit/audit.json")
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    archive = out_dir / EXPORT_NAME
    if archive.exists():
        raise FileExistsError(f"export already exists: {archive}")
    base = root.parent.parent.parent
    files = sorted(p for d in INCLUDED if (root / d).exists() for p in (root / d).rglob("*") if p.is_file())
    manifest = [{"path": str(p.relative_to(base)), "bytes": p.stat().st_size, "sha256": file_sha256(p)}
                for p in files]
    code = [{"path": f"code/{name}", "bytes": (PACKAGE_ROOT / name).stat().st_size,
             "sha256": file_sha256(PACKAGE_ROOT / name)} for name in FIX1_PACKAGE_FILES]
    atomic_json_dump({"protocol_version": PROTOCOL_VERSION, "audit_passed": audit.get("audit_passed"),
                      "files": manifest, "code": code}, root / "EXPORT_MANIFEST.json")
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as z:
        for p in files:
            z.write(p, str(p.relative_to(base)))
        z.write(root / "EXPORT_MANIFEST.json", str((root / "EXPORT_MANIFEST.json").relative_to(base)))
        for name in FIX1_PACKAGE_FILES:
            z.write(PACKAGE_ROOT / name, f"code/experiment74_reprover_beam_candidates_fix1/{name}")
    sha = file_sha256(archive)
    (archive.parent / (archive.name + ".sha256")).write_text(f"{sha}  {archive.name}\n", encoding="utf-8")
    print(json.dumps({"archive": str(archive), "sha256": sha, "files": len(files),
                      "audit_passed": audit.get("audit_passed")}, indent=2))
    return archive


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(FIX1_ROOT))
    parser.add_argument("--out-dir", default=str(MZX_ROOT / "exports"))
    return parser.parse_args()


if __name__ == "__main__":
    export(parse_args())
