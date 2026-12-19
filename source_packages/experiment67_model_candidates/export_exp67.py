"""Export the Exp67 artifact root into one archive with a manifest and SHA-256 file.

Checkouts, build products, caches and model weights are not exported; the
weights are identified by repository, revision and the SHA-256 of every file
in frozen/generation_protocol.json. The archive holds the inputs, every sample
and its log-probability, the candidates, the protocols, the execution rows,
the analysis, the audit and the content store.
"""
from __future__ import annotations

import argparse
import json
import zipfile
from pathlib import Path

from experiment67_protocol import (
    ARTIFACT_ROOT, MZX_ROOT, PACKAGE_ROOT, PACKAGE_FILES, PROTOCOL_VERSION, atomic_json_dump,
    file_sha256, read_json,
)

INCLUDED = ("inputs", "generation", "candidates", "frozen", "environment", "preflight",
            "execution", "analysis", "audit", "content_store", "generated", "logs")


def export(args: argparse.Namespace) -> Path:
    root = Path(args.artifact_root).resolve()
    audit = read_json(root / "audit/audit.json")
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    archive = out_dir / "experiment67_model_candidates_results.zip"
    if archive.exists():
        raise FileExistsError(f"export already exists: {archive}")
    base = root.parent.parent.parent
    files = sorted(p for d in INCLUDED if (root / d).exists() for p in (root / d).rglob("*") if p.is_file())
    manifest = [{"path": str(p.relative_to(base)), "bytes": p.stat().st_size, "sha256": file_sha256(p)}
                for p in files]
    code = [{"path": f"code/{name}", "bytes": (PACKAGE_ROOT / name).stat().st_size,
             "sha256": file_sha256(PACKAGE_ROOT / name)} for name in PACKAGE_FILES]
    atomic_json_dump({"protocol_version": PROTOCOL_VERSION, "audit_passed": audit.get("audit_passed"),
                      "files": manifest, "code": code}, root / "EXPORT_MANIFEST.json")
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as z:
        for p in files:
            z.write(p, str(p.relative_to(base)))
        z.write(root / "EXPORT_MANIFEST.json", str((root / "EXPORT_MANIFEST.json").relative_to(base)))
        for name in PACKAGE_FILES:
            z.write(PACKAGE_ROOT / name, f"code/experiment67_model_candidates/{name}")
    sha = file_sha256(archive)
    (archive.parent / (archive.name + ".sha256")).write_text(f"{sha}  {archive.name}\n", encoding="utf-8")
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
