"""Copy the Exp67 roots and the states the models saw. Seconds; nothing is executed.

The formal and pilot inputs of Exp67 (inputs/formal.jsonl and inputs/pilot.jsonl
of the Exp67 results archive) are copied byte for byte, after checking the
archive's SHA-256, the seal and record of the Exp67 inputs receipt, and the
SHA-256 of both files recorded in it. Exp74 therefore shows the generator
exactly the states Exp67 showed it. The inputs are never overwritten.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import zipfile
from pathlib import Path
from typing import Any

from experiment74_protocol import (
    ARTIFACT_ROOT, EXP67_RESULTS, FRAMES, MZX_ROOT, PROTOCOL_VERSION, assert_sealed, atomic_json_dump, file_sha256,
    seal,
)


def locate(explicit: str | None) -> Path:
    for path in ([Path(explicit)] if explicit else [MZX_ROOT / "exports" / EXP67_RESULTS["name"],
                                                    MZX_ROOT / EXP67_RESULTS["name"]]):
        if path.is_file():
            if file_sha256(path) != EXP67_RESULTS["sha256"]:
                raise ValueError(f"not the Exp67 results archive: {path}")
            return path.resolve()
    raise FileNotFoundError(f"{EXP67_RESULTS['name']} not found; pass --exp67-results")


def build(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    target = root / "inputs/receipt.json"
    if target.exists():
        raise FileExistsError(f"inputs already built: {target}")
    archive = locate(args.exp67_results)
    prefix = EXP67_RESULTS["prefix"]
    with zipfile.ZipFile(archive) as z:
        receipt = json.loads(z.read(prefix + "inputs/receipt.json").decode("utf-8"))
        assert_sealed(receipt, "Exp67 inputs receipt")
        if receipt["record_sha256"] != EXP67_RESULTS["inputs_receipt_record_sha256"]:
            raise ValueError("the Exp67 inputs receipt is not the recorded one")
        files = {}
        for name in ("formal.jsonl", "pilot.jsonl"):
            data = z.read(prefix + "inputs/" + name)
            if hashlib.sha256(data).hexdigest() != receipt["files"][name]:
                raise ValueError(f"the Exp67 inputs file {name} does not match its receipt")
            out = root / "inputs" / name
            out.parent.mkdir(parents=True, exist_ok=True)
            with out.open("xb") as handle:
                handle.write(data)
            files[name] = file_sha256(out)
    rows = {name: [json.loads(line) for line in (root / "inputs" / name).read_text(encoding="utf-8").splitlines()
                   if line.strip()] for name in files}
    value = seal({
        "version": 1, "protocol_version": PROTOCOL_VERSION, "rule": __doc__,
        "exp67_results": {"path": str(archive), "sha256": EXP67_RESULTS["sha256"]},
        "exp67_inputs_receipt_record_sha256": receipt["record_sha256"],
        "formal_roots": len(rows["formal.jsonl"]), "pilot_roots": len(rows["pilot.jsonl"]),
        "formal_by_arm": {arm: sum(r["arm"] == arm for r in rows["formal.jsonl"]) for arm in ("start", "other", "middle")},
        "formal_by_frame": {f: sum(r["frame"] == f for r in rows["formal.jsonl"]) for f in FRAMES},
        "files": files, "scientific_candidate_tactics_executed": 0,
    })
    atomic_json_dump(value, target)
    print(json.dumps({k: value[k] for k in ("formal_roots", "pilot_roots", "formal_by_arm", "formal_by_frame")},
                     indent=2))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--exp67-results")
    return parser.parse_args()


if __name__ == "__main__":
    build(parse_args())
