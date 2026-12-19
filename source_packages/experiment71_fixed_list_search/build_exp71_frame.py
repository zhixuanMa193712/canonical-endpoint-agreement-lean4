"""Take the roots of Exp71 from the Exp68 results archive and remove the near copies. Seconds; no Lean.

Exp71 searches the roots that Exp68 and Exp70 searched: 4 pilot roots and 93
formal roots. For each root the frame keeps every field of the frozen Exp68
target and adds three things.

- ``candidate_panel``: the Exp68 panel without ring_nf, the Aesop configuration
  with maxRuleApplications := 16 and ``constructor <;> try assumption``, unless
  the tactic is an authored step of the root. The order of the other tactics is
  unchanged. The Exp68 panel is kept as ``exp68_candidate_panel``.
- ``exp68_live_witness_steps``: the authored proof as Exp68 replayed it live,
  step by step, with the text keys before and after each step (from the Exp68
  requalification receipts). requalify_exp71.py replays it again and must
  find the same text keys.
- the SHA-256 of the Exp68 target record and requalification receipt.

The checks: the archive's SHA-256, the seals of the Exp68 designs, targets and
receipts, the SHA-256 of the target files (the same files Exp70 copied), and
that every live witness map of Exp68 is the one its receipt gives. The frame
is never overwritten.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import zipfile
from pathlib import Path
from typing import Any

from experiment71_protocol import (
    ARTIFACT_ROOT, EXP68, EXP68_GENERIC_TACTICS, EXP68_TARGETS_SHA256, EXPECTED_ROOTS, PROTOCOL_VERSION,
    REMOVED_GENERIC_TACTICS, REPO_COMMIT, STRATA, VERSION, assert_sealed, atomic_json_dump, atomic_jsonl_dump,
    file_sha256, find_archive, json_sha256, reduced_panel, seal,
)


def frame_target(old: dict[str, Any], receipt: dict[str, Any]) -> dict[str, Any]:
    steps = [{"step_index": int(s["step_index"]), "tactic": s["tactic"], "kind": s["kind"],
              "terminal": s.get("terminal") is True, "before_endpoint_key": s["before_endpoint_key"],
              "after_endpoint_key": s.get("after_endpoint_key")} for s in receipt["live_witness_steps"]]
    if [s["tactic"] for s in steps] != list(old["authored_witness_tactics"]):
        raise ValueError(f"root {old['target_id']}: the Exp68 replay is not the authored proof")
    if steps[0]["before_endpoint_key"] != old["live_initial_endpoint_key"]:
        raise ValueError(f"root {old['target_id']}: the Exp68 replay does not start at the recorded initial key")
    if {s["before_endpoint_key"]: s["tactic"] for s in steps} != old["live_witness_next_tactic_by_endpoint"]:
        raise ValueError(f"root {old['target_id']}: the Exp68 witness map is not its replay")
    if not steps[-1]["terminal"] or any(s["terminal"] for s in steps[:-1]):
        raise ValueError(f"root {old['target_id']}: the Exp68 replay does not end with the last step")
    panel = reduced_panel(old["candidate_panel"], old["authored_witness_tactics"])
    removed = [t for t in old["candidate_panel"] if t not in panel]
    generic = [t for t in old["candidate_panel"] if t not in set(old["authored_witness_tactics"])]
    value = {k: v for k, v in old.items() if k not in ("record_sha256", "protocol_version", "version")}
    value.update({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION,
        "exp68_target_record_sha256": old["record_sha256"],
        "exp68_requalification_receipt_sha256": receipt["record_sha256"],
        "exp68_candidate_panel": list(old["candidate_panel"]),
        "exp68_candidate_panel_sha256": old["candidate_panel_sha256"],
        "candidate_panel": panel, "candidate_panel_sha256": json_sha256(panel),
        "removed_generic_tactics": removed, "exp68_generic_tactics_at_root": len(generic),
        "exp68_live_witness_steps": steps,
    })
    return seal(value)


def build(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    receipt_path = root / "frame/receipt.json"
    if receipt_path.exists():
        raise FileExistsError(f"the Exp71 frame already exists: {receipt_path}")
    archive = find_archive(EXP68["results_name"], args.exp68_results)
    if file_sha256(archive) != EXP68["results_sha256"]:
        raise ValueError(f"not the Exp68 results archive ({EXP68['results_sha256'][:12]}…): {archive}")
    stages: dict[str, Any] = {}
    out_rows: dict[str, list[dict[str, Any]]] = {}
    with zipfile.ZipFile(archive) as z:
        for stage in ("pilot", "formal"):
            prefix = f"{EXP68['prefix']}{stage}/frozen/"
            design = json.loads(z.read(prefix + "design.json").decode("utf-8"))
            assert_sealed(design, f"Exp68 {stage} design")
            if design.get("protocol_version") != EXP68["protocol_version"] or design.get("stage") != stage:
                raise ValueError(f"the Exp68 {stage} design is not what Exp71 expects")
            raw = z.read(prefix + "targets.jsonl")
            if hashlib.sha256(raw).hexdigest() != design["targets_sha256"] or \
                    hashlib.sha256(raw).hexdigest() != EXP68_TARGETS_SHA256[stage]:
                raise ValueError(f"the Exp68 {stage} targets are not the recorded file")
            targets = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
            if [t["target_id"] for t in targets] != design["root_order"] or len(targets) != EXPECTED_ROOTS[stage]:
                raise ValueError(f"the Exp68 {stage} targets are not the {EXPECTED_ROOTS[stage]} frozen roots")
            rows = []
            for old in targets:
                assert_sealed(old, f"Exp68 target {old.get('target_id')}")
                if old.get("repo_commit") not in (None, REPO_COMMIT):
                    raise ValueError("an Exp68 target belongs to another mathlib commit")
                if old.get("candidate_panel_sha256") != json_sha256(old["candidate_panel"]):
                    raise ValueError("an Exp68 candidate panel changed")
                receipt = json.loads(z.read(f"{EXP68['prefix']}requalification/receipts/{old['target_id']}.json")
                                     .decode("utf-8"))
                assert_sealed(receipt, f"Exp68 requalification {old['target_id']}")
                if receipt.get("target_id") != old["target_id"] or receipt.get("qualification_gate") is not True:
                    raise ValueError(f"the Exp68 requalification of {old['target_id']} did not pass")
                row = frame_target(old, receipt)
                if row["exp68_generic_tactics_at_root"] + sum(
                        t in row["exp68_candidate_panel"] for t in set(row["authored_witness_tactics"])) \
                        != len(row["exp68_candidate_panel"]):
                    raise ValueError("an Exp68 panel holds a tactic twice")
                rows.append(row)
            out_rows[stage] = rows
            removed_counts = {t: sum(t in r["removed_generic_tactics"] for r in rows) for t in REMOVED_GENERIC_TACTICS}
            stages[stage] = {
                "roots": len(rows), "exp68_targets_sha256": design["targets_sha256"],
                "exp68_design_record_sha256": design["record_sha256"],
                "roots_by_set_and_stratum": {s: {st: sum(t["set"] == s and t["stratum"] == st for t in rows)
                                                 for st in STRATA} for s in sorted({t["set"] for t in rows})},
                "roots_where_each_tactic_was_removed": removed_counts,
                "roots_keeping_a_near_copy_as_authored_step": sum(
                    any(t in r["candidate_panel"] for t in REMOVED_GENERIC_TACTICS) for r in rows),
                "panel_sizes_exp68": sorted({len(r["exp68_candidate_panel"]) for r in rows}),
                "panel_sizes_exp71": sorted({len(r["candidate_panel"]) for r in rows}),
                "exp68_budgets": design["budgets"],
            }
            if any(r["exp68_generic_tactics_at_root"] > EXP68_GENERIC_TACTICS for r in rows):
                raise ValueError("an Exp68 root has more generic tactics than the 24 of the panel")
    for stage, rows in out_rows.items():
        out = root / f"frame/targets_{stage}.jsonl"
        if out.exists():
            raise FileExistsError(out)
        atomic_jsonl_dump(rows, out)
    value = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION,
        "exp68_results": {"name": EXP68["results_name"], "sha256": EXP68["results_sha256"]},
        "source": "the frozen targets and requalification receipts of Exp68; near copies removed from the panel",
        "removed_generic_tactics": list(REMOVED_GENERIC_TACTICS),
        "stages": stages,
        "targets_pilot_sha256": file_sha256(root / "frame/targets_pilot.jsonl"),
        "targets_formal_sha256": file_sha256(root / "frame/targets_formal.jsonl"),
    })
    atomic_json_dump(value, receipt_path)
    print(json.dumps({stage: {k: stages[stage][k] for k in (
        "roots", "roots_by_set_and_stratum", "roots_where_each_tactic_was_removed", "panel_sizes_exp71")}
        for stage in stages} | {"frame_receipt_sha256": file_sha256(receipt_path)}, indent=2, ensure_ascii=False))
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--exp68-results", help="default MZX/exports/ or MZX/" + EXP68["results_name"])
    build(parser.parse_args())
