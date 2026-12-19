"""Take the roots of Exp70 from the Exp68 results archive. Seconds; no Lean.

Exp70 searches exactly the roots that Exp68 searched: its four pilot roots and
its 93 formal roots, with their candidate panels, authored witnesses and
initial keys. The frozen target files of Exp68 are copied byte for byte from
the archive, after checking the archive's SHA-256, the seals of both Exp68
designs and the SHA-256 of the target files recorded in them. Nothing is
requalified: the search worker refuses a root whose live initial state does
not have the text key recorded for it, and the analysis compares every text
policy with its Exp68 receipt.

The frame is never overwritten.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import zipfile
from pathlib import Path
from typing import Any

from experiment70_protocol import (
    ARTIFACT_ROOT, EXP68, EXPECTED_ROOTS, PROTOCOL_VERSION, REPO_COMMIT, STRATA, VERSION, assert_sealed,
    atomic_json_dump, file_sha256, find_archive, json_sha256, read_json, seal,
)


def build(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    receipt_path = root / "frame/receipt.json"
    if receipt_path.exists():
        raise FileExistsError(f"the Exp70 frame already exists: {receipt_path}")
    archive = find_archive(EXP68["results_name"], args.exp68_results)
    if file_sha256(archive) != EXP68["results_sha256"]:
        raise ValueError(f"not the Exp68 results archive ({EXP68['results_sha256'][:12]}…): {archive}")
    stages: dict[str, Any] = {}
    (root / "frame").mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as z:
        for stage in ("pilot", "formal"):
            prefix = f"{EXP68['prefix']}{stage}/frozen/"
            design = json.loads(z.read(prefix + "design.json").decode("utf-8"))
            assert_sealed(design, f"Exp68 {stage} design")
            if design.get("protocol_version") != EXP68["protocol_version"] or design.get("stage") != stage:
                raise ValueError(f"the Exp68 {stage} design is not what Exp70 expects")
            raw = z.read(prefix + "targets.jsonl")
            if hashlib.sha256(raw).hexdigest() != design["targets_sha256"]:
                raise ValueError(f"the Exp68 {stage} targets do not match their design")
            targets = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
            for target in targets:
                assert_sealed(target, f"Exp68 target {target.get('target_id')}")
                if target.get("repo_commit") not in (None, REPO_COMMIT):
                    raise ValueError("an Exp68 target belongs to another mathlib commit")
                if target.get("candidate_panel_sha256") != json_sha256(target["candidate_panel"]):
                    raise ValueError("an Exp68 candidate panel changed")
            if [t["target_id"] for t in targets] != design["root_order"]:
                raise ValueError(f"the Exp68 {stage} targets are not in their frozen order")
            if len(targets) != EXPECTED_ROOTS[stage]:
                raise ValueError(f"{len(targets)} Exp68 {stage} roots, expected {EXPECTED_ROOTS[stage]}")
            out = root / f"frame/targets_{stage}.jsonl"
            with out.open("xb") as handle:
                handle.write(raw)
            stages[stage] = {
                "roots": len(targets), "targets_sha256": design["targets_sha256"],
                "exp68_design_record_sha256": design["record_sha256"],
                "exp68_design_file_sha256": hashlib.sha256(z.read(prefix + "design.json")).hexdigest(),
                "roots_by_set_and_stratum": {s: {st: sum(t["set"] == s and t["stratum"] == st for t in targets)
                                                 for st in STRATA} for s in sorted({t["set"] for t in targets})},
                "exp68_budgets": design["budgets"],
            }
    value = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION,
        "exp68_results": {"name": EXP68["results_name"], "sha256": EXP68["results_sha256"]},
        "source": "the frozen targets of Exp68, copied byte for byte",
        "stages": stages,
        "targets_pilot_sha256": file_sha256(root / "frame/targets_pilot.jsonl"),
        "targets_formal_sha256": file_sha256(root / "frame/targets_formal.jsonl"),
    })
    atomic_json_dump(value, receipt_path)
    print(json.dumps({stage: {k: stages[stage][k] for k in ("roots", "roots_by_set_and_stratum")}
                      for stage in stages} | {"frame_receipt_sha256": file_sha256(receipt_path)}, indent=2))
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--exp68-results", help="default MZX/exports/ or MZX/" + EXP68["results_name"])
    build(parser.parse_args())
