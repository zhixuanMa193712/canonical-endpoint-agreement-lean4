"""Fix the roots of the Exp73 pilot or formal stage from the qualification. Seconds; never overwrites.

Pilot: the first 2 qualified theorems of each of the 8 pilot repositories, with the qualified
middle step of each theorem where there is one. Formal: in every repository, the next qualified
theorems after the pilot ones, --starts of them (default 16; fewer where the repository has
fewer), with their middle steps. The formal roots can be fixed only after the pilot passed its
gate; --starts may be raised up to 24 if the pilot found too few pairs, after running
qualify_exp73.py with the same --starts. The state of every root is the printed state that the
qualification recorded, which is what the generator sees.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from experiment73_protocol import (
    ARTIFACT_ROOT, MAX_STARTS_PER_REPOSITORY, PILOT_STARTS, PROTOCOL_VERSION, STAGES, STARTS_PER_REPOSITORY,
    VERSION, assert_sealed, atomic_json_dump, file_sha256, load_text, read_json, read_jsonl, sealed_receipt, seal,
    text_sha256, write_once_jsonl,
)
from qualify_exp73 import State

FIELDS = ("root_id", "kind", "slug", "commit", "file_path", "decl_name", "theorem_id", "rid", "target_pos",
          "target_end_pos", "source_file_sha256", "authored_tactic", "rank")


def freeze(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    stage = args.stage
    target = root / "frame" / stage / "receipt.json"
    if target.exists():
        raise FileExistsError(f"the Exp73 {stage} roots are fixed: {target}")
    pool = sealed_receipt(root / "pool/receipt.json", "Exp73 pool")
    qualification = read_json(root / "qualification/summary.json")
    assert_sealed(qualification, "Exp73 qualification summary")
    if qualification["pool_receipt_sha256"] != file_sha256(root / "pool/receipt.json"):
        raise ValueError("the qualification belongs to another pool")
    mapping = read_json(root / "environment/checkout_map.json")["repositories"]
    if file_sha256(root / "environment/checkout_map.json") != qualification["checkout_map_sha256"]:
        raise ValueError("the checkout map changed after the qualification")
    starts_per_repo = args.starts if stage == "formal" else 0
    if stage == "formal" and not 1 <= starts_per_repo <= min(MAX_STARTS_PER_REPOSITORY,
                                                             qualification["starts_per_repository"]):
        raise ValueError(f"--starts must be at most the --starts of the last qualification "
                         f"({qualification['starts_per_repository']}); rerun qualify_exp73.py first")
    pilot_sha = None
    if stage == "formal":
        pilot = read_json(root / "analysis/pilot/summary.json")
        assert_sealed(pilot, "Exp73 pilot analysis")
        if pilot.get("pilot_go") is not True:
            raise ValueError("the Exp73 pilot did not pass its gate")
        pilot_sha = file_sha256(root / "analysis/pilot/summary.json")
    state = State(root, [s for s in read_jsonl(root / "pool/starts.jsonl") if s["slug"] in mapping],
                  read_jsonl(root / "pool/middles.jsonl"))
    by_id = {r["root_id"]: r for r in read_jsonl(root / "qualification/roots.jsonl")}
    pilot_repos = set(pool["pilot_repositories"])
    roots: list[dict[str, Any]] = []
    shortfall = {}
    for slug in pool["repositories"]:
        if slug not in mapping:
            shortfall[slug] = "no checkout"
            continue
        skip = PILOT_STARTS if slug in pilot_repos else 0
        if stage == "pilot":
            if slug not in pilot_repos:
                continue
            need = PILOT_STARTS
        else:
            need = skip + starts_per_repo
        chosen, todo, exhausted = state.used_starts(slug, need)
        if todo:
            raise ValueError(f"{slug}: the qualification has not reached {need} theorems; rerun qualify_exp73.py")
        mine = chosen[:PILOT_STARTS] if stage == "pilot" else chosen[skip:]
        if exhausted:
            shortfall[slug] = f"{len(mine)} theorems"
        for s in mine:
            middle, nxt = state.middle_status(s["root_id"])
            if nxt is not None:
                raise ValueError(f"{s['root_id']}: its middle steps are not decided; rerun qualify_exp73.py")
            for c in [s] + ([middle] if middle else []):
                q = by_id[c["root_id"]]
                if not q["qualified"]:
                    raise ValueError(f"{c['root_id']} is not qualified")
                raw = load_text(root, "state_raw", q["initial"]["raw_state_sha256"])
                value = {k: c.get(k) for k in FIELDS}
                value.update({"stage": stage, "arm": q["arm"], "project": mapping[slug], "start_id": c.get("start_id"),
                              "position": q["position"], "env_mode": q["env_mode"], "initial": q["initial"],
                              "original": q["original"], "state": raw, "state_sha256": text_sha256(raw),
                              "qualification_row_sha256": q["row_sha256"], "file": c["root_id"].replace(":", "__")})
                roots.append(value)
    if not roots:
        raise ValueError(f"no Exp73 {stage} root")
    if stage == "formal":
        pilot_ids = {r["root_id"] for r in read_jsonl(root / "frame/pilot/roots.jsonl")}
        if pilot_ids & {r["root_id"] for r in roots}:
            raise ValueError("a pilot root is also a formal root")
    write_once_jsonl(roots, root / "frame" / stage / "roots.jsonl", f"Exp73 {stage} roots")
    value = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage,
        "starts_per_repository": starts_per_repo if stage == "formal" else PILOT_STARTS,
        "pool_receipt_sha256": file_sha256(root / "pool/receipt.json"),
        "qualification_summary_sha256": file_sha256(root / "qualification/summary.json"),
        "pilot_analysis_sha256": pilot_sha,
        "roots": len(roots), "by_arm": dict(Counter(r["arm"] for r in roots)),
        "repositories": len({r["slug"] for r in roots}), "shortfall": shortfall,
        "files": {"roots.jsonl": file_sha256(root / "frame" / stage / "roots.jsonl")},
    })
    atomic_json_dump(value, target)
    print(json.dumps({k: value[k] for k in ("stage", "roots", "by_arm", "repositories", "shortfall")}, indent=2))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--stage", required=True, choices=STAGES)
    parser.add_argument("--starts", type=int, default=STARTS_PER_REPOSITORY)
    return parser.parse_args()


if __name__ == "__main__":
    freeze(parse_args())
