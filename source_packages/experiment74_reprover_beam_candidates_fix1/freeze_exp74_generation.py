"""Freeze the Exp74 generation before the formal beam searches run.

The generation protocol binds the code that copies the inputs, runs the beam
searches and turns their outputs into candidates, the inputs, the SHA-256 of
every model file (which must be those of Exp67), the beam widths and settings,
and the pilot receipts. It is written once, after the pilot has been checked.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path
from typing import Any

from experiment74_protocol import (
    ARTIFACT_ROOT, BEAM, CHUNK_SIZE, GENERATION_FILES, MODEL, MODEL_DIR, MODEL_SPEC, PROTOCOL_VERSION, WIDTHS,
    assert_sealed, atomic_json_dump, file_sha256, implementation_locks, read_json, seal,
)
from generate_exp74 import model_files


def freeze(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    target = root / "frozen/generation_protocol.json"
    if target.exists():
        raise FileExistsError(f"generation already frozen: {target}")
    for relative in ("inputs/receipt.json", "generation/pilot/receipt.json", "candidates/pilot_receipt.json",
                     "preflight/preflight.json"):
        assert_sealed(read_json(root / relative), relative)
    if read_json(root / "generation/pilot/receipt.json").get("generation_complete") is not True:
        raise ValueError("the pilot generation is not complete")
    if read_json(root / "preflight/preflight.json").get("preflight_passed") is not True:
        raise ValueError("the preflight did not pass")
    files = model_files(Path(args.model_dir))
    if files["files_sha256"] != MODEL_SPEC["files_sha256"]:
        raise ValueError("the model files are not those of Exp67")
    value = seal({
        "version": 1, "protocol_version": PROTOCOL_VERSION,
        "frozen_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "generation_locks": implementation_locks(GENERATION_FILES),
        "inputs_receipt_sha256": file_sha256(root / "inputs/receipt.json"),
        "pilot_generation_receipt_sha256": file_sha256(root / "generation/pilot/receipt.json"),
        "pilot_candidates_receipt_sha256": file_sha256(root / "candidates/pilot_receipt.json"),
        "preflight_sha256": file_sha256(root / "preflight/preflight.json"),
        "model": MODEL, "model_spec": MODEL_SPEC, "model_files": files["files"],
        "model_files_sha256": files["files_sha256"], "widths": list(WIDTHS), "beam": BEAM, "chunk_size": CHUNK_SIZE,
    })
    atomic_json_dump(value, target)
    print(json.dumps({"generation_protocol_sha256": file_sha256(target), "frozen_at_utc": value["frozen_at_utc"],
                      "model_files": len(files["files"])}, indent=2))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--model-dir", default=str(MODEL_DIR))
    return parser.parse_args()


if __name__ == "__main__":
    freeze(parse_args())
