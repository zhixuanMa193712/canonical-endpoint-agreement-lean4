"""Collect the Exp67 roots and the state each model is shown.

Formal roots are the 608 Exp65 roots, read from the exported Exp65 results,
and the Exp66 frame roots, read from the frozen Exp66 artifact root. Pilot
roots are Exp66 spare roots (qualified steps that are in no sample): the first
four case-series and sixteen strict-frame repositories that have one. The
state of a root is the pre-state recorded in its own row (the raw text the
measurement worker renders, which matches the LeanDojo state format).
Nothing is executed here.
"""
from __future__ import annotations

import argparse
import json
import zipfile
from pathlib import Path
from typing import Any

from experiment67_protocol import (
    ARTIFACT_ROOT, EXP65_RESULTS, EXP66_ROOT, FRAMES, MZX_ROOT, PILOT_ROOTS, PROTOCOL_VERSION,
    assert_sealed, atomic_json_dump, atomic_jsonl_dump, file_sha256, read_json, safe_slug, seal,
    text_sha256,
)

ROOT_KEYS = ("frame", "slug", "commit", "file_path", "source_file_sha256", "theorem_id", "rid",
             "target_pos", "target_end_pos", "authored_tactic")


def locate_exp65_results(explicit: str | None) -> Path:
    candidates = [Path(explicit)] if explicit else [
        MZX_ROOT / "exports" / EXP65_RESULTS["name"], MZX_ROOT / EXP65_RESULTS["name"]]
    for path in candidates:
        if path.is_file():
            if file_sha256(path) != EXP65_RESULTS["sha256"]:
                raise ValueError(f"Exp65 results archive hash mismatch: {path}")
            return path.resolve()
    raise FileNotFoundError(f"Exp65 results not found; pass --exp65-results. Tried: {candidates}")


def root_file(root_id: str) -> str:
    return root_id.replace(":", "__")


def exp65_roots(archive_path: Path) -> list[dict[str, Any]]:
    prefix = EXP65_RESULTS["prefix"]
    out = []
    with zipfile.ZipFile(archive_path) as archive:
        for r in json.loads(archive.read(prefix + "frame/roots.json").decode("utf-8")):
            row = json.loads(archive.read(
                prefix + f"execution/rows/{r['frame']}/{safe_slug(r['slug'])}/{r['rid']}.json").decode("utf-8"))
            assert_sealed(row, f"Exp65 row {r['root_id']}")
            if row.get("worker_ok") is not True:
                continue
            sha = row["initial_endpoint"]["raw_state_sha256"]
            state = archive.read(prefix + f"content_store/endpoint_raw/{sha[:2]}/{sha}.txt").decode("utf-8")
            if text_sha256(state) != sha:
                raise ValueError(f"Exp65 state hash mismatch: {r['root_id']}")
            start = (row.get("position") or {}).get("theoremStart") is True
            root_id = f"exp65:{r['frame']}:{r['rid']}"
            out.append({**{k: r[k] for k in ROOT_KEYS}, "root_id": root_id, "file": root_file(root_id),
                        "source": "exp65", "arm": "start" if start else "other", "stratum": None,
                        "decl_name": r["full_name"], "state": state, "state_sha256": sha,
                        "leandojo_trace_match": row.get("trace_root_match"),
                        "source_root_id": r["root_id"]})
    return out


def exp66_roots(root: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    protocol_path = root / "frozen/protocol.json"
    protocol = read_json(protocol_path)
    assert_sealed(protocol, "Exp66 protocol")
    for name, sha in protocol["frame_files"].items():
        if file_sha256(root / "frame" / name) != sha:
            raise ValueError(f"Exp66 frame file changed after its freeze: {name}")

    def convert(r: dict[str, Any], source: str) -> dict[str, Any]:
        path = root / "qualification/rows" / r["frame"] / safe_slug(r["slug"]) / f"{r['rid']}.json"
        row = read_json(path)
        assert_sealed(row, f"Exp66 qualification row {r['root_id']}")
        if row.get("theorem_id") != r["theorem_id"] or row.get("worker_ok") is not True:
            raise ValueError(f"Exp66 qualification row does not match its root: {r['root_id']}")
        sha = row["initial_endpoint"]["raw_state_sha256"]
        state = (root / "content_store/endpoint_raw" / sha[:2] / f"{sha}.txt").read_text(encoding="utf-8")
        if text_sha256(state) != sha:
            raise ValueError(f"Exp66 state hash mismatch: {r['root_id']}")
        root_id = f"{source}:{r['frame']}:{r['rid']}"
        return {**{k: r[k] for k in ROOT_KEYS}, "root_id": root_id, "file": root_file(root_id),
                "source": source, "arm": "middle" if source == "exp66" else "pilot",
                "stratum": r["stratum"], "decl_name": r["decl_name"], "state": state, "state_sha256": sha,
                "leandojo_trace_match": None, "source_root_id": r["root_id"]}

    formal = [convert(r, "exp66") for r in read_json(root / "frame/roots.json")]
    spares = sorted(read_json(root / "frame/spares.json"), key=lambda r: (FRAMES.index(r["frame"]), r["slug"]))
    quota, chosen = dict(PILOT_ROOTS), []
    for spare in spares:
        if quota[spare["frame"]] > 0:
            quota[spare["frame"]] -= 1
            chosen.append(convert(spare, "pilot"))
    receipt = {"exp66_protocol_sha256": file_sha256(protocol_path),
               "exp66_frame_files": protocol["frame_files"], "exp66_root": str(root)}
    return formal, chosen, receipt


def build(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    target = root / "inputs/receipt.json"
    if target.exists():
        raise FileExistsError(f"inputs already built: {target}")
    archive = locate_exp65_results(args.exp65_results)
    a = exp65_roots(archive)
    b, pilot, exp66 = exp66_roots(Path(args.exp66_root).resolve())
    formal = a + b
    if len({r["root_id"] for r in formal + pilot}) != len(formal) + len(pilot):
        raise ValueError("duplicate root identifiers")
    atomic_jsonl_dump(formal, root / "inputs/formal.jsonl")
    atomic_jsonl_dump(pilot, root / "inputs/pilot.jsonl")
    lengths = sorted(len(r["state"]) for r in formal)
    value = seal({
        "version": 1, "protocol_version": PROTOCOL_VERSION, "rule": __doc__,
        "exp65_results": {"path": str(archive), "sha256": EXP65_RESULTS["sha256"]},
        **exp66,
        "formal_roots": len(formal), "pilot_roots": len(pilot),
        "formal_by_arm": {arm: sum(r["arm"] == arm for r in formal) for arm in ("start", "other", "middle")},
        "formal_by_frame": {f: sum(r["frame"] == f for r in formal) for f in FRAMES},
        "state_characters": {"min": lengths[0], "median": lengths[len(lengths) // 2], "max": lengths[-1]}
        if lengths else {},
        "files": {name: file_sha256(root / "inputs" / name) for name in ("formal.jsonl", "pilot.jsonl")},
        "scientific_candidate_tactics_executed": 0,
    })
    atomic_json_dump(value, target)
    print(json.dumps({k: value[k] for k in ("formal_roots", "pilot_roots", "formal_by_arm", "formal_by_frame",
                                            "state_characters")}, indent=2))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--exp65-results")
    parser.add_argument("--exp66-root", default=str(EXP66_ROOT))
    return parser.parse_args()


if __name__ == "__main__":
    build(parse_args())
