"""Freeze the Exp67 generation before the formal samples are drawn.

The generation protocol binds the code that builds the inputs, samples the
tactics and turns samples into candidates, the inputs, the SHA-256 of every
file of both downloaded models, the sampling settings and seeds, and the pilot
receipts. It is written once, after the pilot has been checked.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path
from typing import Any

from experiment67_protocol import (
    ARTIFACT_ROOT, CHUNK_SIZE, GENERATION_FILES, GENERATION_SEED, MODEL_ORDER, MODEL_ROOT, MODELS,
    PROTOCOL_VERSION, SAMPLES_PER_ROOT, SAMPLING, TOP_SENSITIVITY, assert_sealed, atomic_json_dump, file_sha256,
    implementation_locks, read_json, seal,
)
from generate_exp67 import model_files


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
    models = {}
    for model in MODEL_ORDER:
        files = model_files(Path(args.model_root) / model)
        if not files["files"]:
            raise FileNotFoundError(f"no model files for {model}")
        models[model] = {**MODELS[model], "files_sha256": files["files_sha256"], "files": files["files"],
                         "revisions": files["revisions"]}
    value = seal({
        "version": 1, "protocol_version": PROTOCOL_VERSION,
        "frozen_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "generation_locks": implementation_locks(GENERATION_FILES),
        "inputs_receipt_sha256": file_sha256(root / "inputs/receipt.json"),
        "pilot_generation_receipt_sha256": file_sha256(root / "generation/pilot/receipt.json"),
        "pilot_candidates_receipt_sha256": file_sha256(root / "candidates/pilot_receipt.json"),
        "preflight_sha256": file_sha256(root / "preflight/preflight.json"),
        "models": models, "sampling": SAMPLING, "samples_per_root": SAMPLES_PER_ROOT,
        "generation_seed": GENERATION_SEED, "chunk_size": CHUNK_SIZE, "top_sensitivity": TOP_SENSITIVITY,
    })
    atomic_json_dump(value, target)
    print(json.dumps({"generation_protocol_sha256": file_sha256(target), "frozen_at_utc": value["frozen_at_utc"],
                      "models": {m: {"files": len(v["files"]), "revisions": v["revisions"]}
                                 for m, v in models.items()}}, indent=2))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--model-root", default=str(MODEL_ROOT))
    return parser.parse_args()


if __name__ == "__main__":
    freeze(parse_args())
