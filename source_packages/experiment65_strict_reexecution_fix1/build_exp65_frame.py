"""Build the Exp65 root frame and reference projections from the two archives.

The frame is the 96 roots of the case series (Exp50 mode M0 inputs) and the
512 roots of the strict frame (Exp64 frozen targets). Nothing is resampled.
The reference projections keep only the content that a re-execution must
reproduce: per branch the status, the goal count and the hashes of the stored
raw, textual and structural states.
"""
from __future__ import annotations

import argparse
import json
import zipfile
from pathlib import Path
from typing import Any

from experiment65_protocol import (
    ARTIFACT_ROOT, CANDIDATES_PER_ROOT, EXPECTED_REPOSITORIES, EXPECTED_ROOTS, MZX_ROOT,
    PROTOCOL_VERSION, SOURCE_ARCHIVES, TARGET_TOOLCHAIN, archived_text_normalizer,
    atomic_json_dump, atomic_jsonl_dump,
    deduplicated_panel, file_sha256, json_sha256, safe_slug, seal, text_sha256,
)

ROOT_KEYS = ("slug", "commit", "file_path", "full_name", "theorem_id", "source_file_sha256",
             "target_pos", "target_end_pos", "authored_tactic", "trace_root_state",
             "trace_root_state_sha256", "ast_sha256")


def locate_archive(label: str, explicit: str | None) -> Path:
    spec = SOURCE_ARCHIVES[label]
    candidates = [Path(explicit)] if explicit else [
        MZX_ROOT / "exports" / spec["name"], MZX_ROOT / spec["name"]]
    for path in candidates:
        if path.is_file():
            observed = file_sha256(path)
            if observed != spec["sha256"]:
                raise ValueError(f"{label} archive hash mismatch: {path} {observed}")
            return path.resolve()
    raise FileNotFoundError(f"{label} archive not found; pass --{label}-zip. Tried: {candidates}")


def zjson(archive: zipfile.ZipFile, name: str) -> Any:
    return json.loads(archive.read(name).decode("utf-8"))


def state_projection(endpoints: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(endpoints, dict):
        return None
    out: dict[str, Any] = {}
    for kind in ("raw", "text48", "struct"):
        entry = endpoints.get(kind) or {}
        out[f"{kind}_state_sha256"] = (entry.get("state") or {}).get("sha256")
        out[f"{kind}_goal_count"] = (entry.get("metadata") or {}).get("goal_count")
    return out


def branch_projection(branch: dict[str, Any]) -> dict[str, Any]:
    return {
        "tactic": branch.get("tactic"),
        "executable": branch.get("executable") is True,
        "goal_count": branch.get("goal_count"),
        "failure_category": branch.get("failure_category"),
        "states": state_projection(branch.get("endpoints")) if branch.get("executable") else None,
    }


def reference_projection(frame: str, row: dict[str, Any], source: str) -> dict[str, Any]:
    return {
        "frame": frame, "source": source, "slug": row["slug"], "theorem_id": row["theorem_id"],
        "worker_ok": row.get("worker_ok") is True, "target_found": row.get("target_found"),
        "pre_goal_count": row.get("pre_goal_count"),
        "candidate_order": row.get("candidate_order"),
        "initial": state_projection(row.get("initial_endpoints")),
        "original_authored": state_projection(row.get("original_authored_endpoints")),
        "authored": branch_projection(row.get("authored") or {}),
        "candidates": [branch_projection(b) for b in row.get("candidates", [])],
    }


def build(args: argparse.Namespace) -> dict[str, Any]:
    out_root = Path(args.artifact_root).resolve() / "frame"
    exp64_path = locate_archive("exp64", args.exp64_zip)
    exp50_path = locate_archive("exp50", args.exp50_zip)
    roots: list[dict[str, Any]] = []
    references: list[dict[str, Any]] = []
    repositories: dict[str, dict[str, Any]] = {}

    with zipfile.ZipFile(exp64_path) as archive:
        prefix = SOURCE_ARCHIVES["exp64"]["prefix"]
        targets = zjson(archive, prefix + "frozen/targets.json")
        repos = zjson(archive, prefix + "frozen/repositories.json")
        for repo in repos:
            if repo.get("lean_toolchain_observed") != TARGET_TOOLCHAIN:
                raise ValueError(f"unexpected toolchain: {repo['slug']}")
            repositories[repo["slug"]] = {
                "frame": "strict_frame", "slug": repo["slug"], "commit": repo["commit"],
                "url": repo["url"], "subdir": repo.get("subdir") or ".",
                "toolchain": TARGET_TOOLCHAIN,
            }
        for target in targets:
            row = zjson(archive, prefix + f"scientific/theorems/{safe_slug(target['slug'])}/{target['rid']}.json")
            if row.get("theorem_id") != target["theorem_id"] or row.get("candidate_order") != target["alternatives"]:
                raise ValueError(f"Exp64 row identity mismatch: {target['rid']}")
            if text_sha256(archived_text_normalizer("strict_frame")(target["trace_root_state"])) != target["trace_root_state_sha256"]:
                raise ValueError(f"Exp64 trace root hash mismatch: {target['rid']}")
            roots.append({"frame": "strict_frame", "rid": target["rid"],
                          **{key: target[key] for key in ROOT_KEYS},
                          "candidates": list(target["alternatives"])})
            references.append(reference_projection("strict_frame", row, "exp64/scientific/theorems"))

    with zipfile.ZipFile(exp50_path) as archive:
        prefix = SOURCE_ARCHIVES["exp50"]["prefix"]
        names = sorted(n for n in archive.namelist()
                       if n.startswith(prefix + "M0/inputs/") and n.endswith(".json"))
        for name in names:
            inp = zjson(archive, name)
            rid = Path(name).stem
            row = zjson(archive, name.replace("/M0/inputs/", "/M0/theorems/"))
            if row.get("theorem_id") != inp["theorem_id"] or row.get("candidate_order") != inp["candidates"]:
                raise ValueError(f"Exp50 row identity mismatch: {rid}")
            if text_sha256(archived_text_normalizer("case_series")(inp["trace_root_state"])) != inp["trace_root_state_sha256"]:
                raise ValueError(f"Exp50 trace root hash mismatch: {rid}")
            repositories.setdefault(inp["slug"], {
                "frame": "case_series", "slug": inp["slug"], "commit": inp["commit"],
                "url": f"https://github.com/{inp['slug']}.git", "subdir": ".",
                "toolchain": TARGET_TOOLCHAIN,
            })
            if repositories[inp["slug"]]["commit"] != inp["commit"]:
                raise ValueError(f"case series commit differs within repository: {inp['slug']}")
            roots.append({"frame": "case_series", "rid": rid,
                          **{key: inp[key] for key in ROOT_KEYS},
                          "candidates": list(inp["candidates"])})
            references.append(reference_projection("case_series", row, "exp50/M0/theorems"))

    rank = {"case_series": 0, "strict_frame": 1}
    paired = sorted(zip(roots, references), key=lambda item: (
        rank[item[0]["frame"]], item[0]["slug"], item[0]["file_path"],
        item[0]["target_pos"], item[0]["theorem_id"]))
    roots = [dict(r, frame_index=i) for i, (r, _) in enumerate(paired)]
    references = [dict(ref, frame_index=i) for i, (_, ref) in enumerate(paired)]
    for root in roots:
        if len(root["candidates"]) != CANDIDATES_PER_ROOT:
            raise ValueError(f"panel size differs: {root['rid']}")
        root["deduplicated_candidates"] = deduplicated_panel(root["candidates"])
        root["root_id"] = f"{root['frame']}:{root['rid']}"
    for frame, expected in EXPECTED_ROOTS.items():
        observed = sum(r["frame"] == frame for r in roots)
        if observed != expected:
            raise ValueError(f"{frame}: {observed} roots, expected {expected}")
    repo_rows = sorted(repositories.values(), key=lambda r: (rank[r["frame"]], r["slug"]))
    for frame, expected in EXPECTED_REPOSITORIES.items():
        if sum(r["frame"] == frame for r in repo_rows) != expected:
            raise ValueError(f"{frame}: repository count differs")
    if len({r["root_id"] for r in roots}) != len(roots):
        raise ValueError("duplicate root identifiers")

    atomic_json_dump(repo_rows, out_root / "repositories.json")
    atomic_json_dump(roots, out_root / "roots.json")
    atomic_jsonl_dump(references, out_root / "reference.jsonl")
    receipt = seal({
        "version": 1, "protocol_version": PROTOCOL_VERSION,
        "source_archives": {
            "exp64": {"path": str(exp64_path), "sha256": SOURCE_ARCHIVES["exp64"]["sha256"]},
            "exp50": {"path": str(exp50_path), "sha256": SOURCE_ARCHIVES["exp50"]["sha256"]},
        },
        "roots": len(roots), "repositories": len(repo_rows),
        "roots_by_frame": {f: sum(r["frame"] == f for r in roots) for f in EXPECTED_ROOTS},
        "files": {name: file_sha256(out_root / name)
                  for name in ("repositories.json", "roots.json", "reference.jsonl")},
        "frame_identity_sha256": json_sha256([r["root_id"] for r in roots]),
    })
    atomic_json_dump(receipt, out_root / "frame_receipt.json")
    print(json.dumps({k: receipt[k] for k in ("roots", "repositories", "roots_by_frame",
                                              "frame_identity_sha256")}, indent=2))
    return receipt


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--exp64-zip")
    parser.add_argument("--exp50-zip")
    return parser.parse_args()


if __name__ == "__main__":
    build(parse_args())
