"""Build the Exp73 candidate roots from the archives. Seconds to minutes; nothing runs.

Theorem starts. For each of the 32 strict-frame repositories, the theorems of the Exp63
screening frame (screening/frames/<repository>.jsonl, the trace roots from which Exp63 and
Exp64 drew the Exp65 roots), without every theorem that Exp65, Exp66 or Exp67 used (the Exp65
roots, the Exp66 roots and the Exp66 spares, which were the Exp67 pilot), ordered by the hash
of Exp63 (seed 630002 and the theorem id). Exp69 used only roots of those experiments.

Middle steps. For each such theorem, its steps in the frozen Exp66 pool (pool/pool.jsonl: not
the first step, a tactic of a tactic sequence, executed once, from one goal, in a theorem
without `sorry`), ordered by the Exp66 selection key.

The pilot repositories are the 8 with the most unused theorems. The pool is written once.
"""
from __future__ import annotations

import argparse
import json
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from experiment73_protocol import (
    ARCHIVES, ARTIFACT_ROOT, FRAME, MIDDLE_ATTEMPTS, PILOT_REPOSITORIES, PROTOCOL_VERSION, START_RANK_SEED, VERSION,
    atomic_json_dump, file_sha256, find_archive, safe_slug, seal, selection_key, write_once_jsonl,
)

START_FIELDS = ("slug", "commit", "file_path", "theorem_id", "rid", "target_pos", "target_end_pos",
                "authored_tactic", "source_file_sha256", "trace_root_state_sha256")
MIDDLE_FIELDS = ("slug", "commit", "file_path", "decl_name", "theorem_id", "theorem_key", "rid", "target_pos",
                 "target_end_pos", "authored_tactic", "source_file_sha256", "step", "stratum", "selection_key")


def zjson(z: zipfile.ZipFile, name: str) -> Any:
    return json.loads(z.read(name).decode("utf-8"))


def zjsonl(z: zipfile.ZipFile, name: str) -> list[dict[str, Any]]:
    return [json.loads(x) for x in z.read(name).decode("utf-8").splitlines() if x.strip()]


def build(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    target = root / "pool/receipt.json"
    if target.exists():
        raise FileExistsError(f"the Exp73 pool exists: {target}")
    paths = {k: find_archive(k, getattr(args, k, None)) for k in ("exp63", "exp65_fix1", "exp66_fix1")}
    p63, p65, p66 = (ARCHIVES[k]["prefix"] for k in ("exp63", "exp65_fix1", "exp66_fix1"))
    used: dict[str, set[tuple[str, str]]] = defaultdict(set)
    with zipfile.ZipFile(paths["exp65_fix1"]) as z:
        repositories = [r for r in zjson(z, p65 + "frame/repositories.json") if r["frame"] == FRAME]
        for r in zjson(z, p65 + "frame/roots.json"):
            used[r["slug"]].add((r["file_path"], r["full_name"]))
    with zipfile.ZipFile(paths["exp66_fix1"]) as z:
        for name in ("frame/roots.json", "frame/spares.json"):
            for r in zjson(z, p66 + name):
                used[r["slug"]].add((r["file_path"], r["decl_name"]))
    commits = {r["slug"]: r["commit"] for r in repositories}
    starts: list[dict[str, Any]] = []
    excluded = Counter()
    with zipfile.ZipFile(paths["exp63"]) as z:
        for repo in repositories:
            slug = repo["slug"]
            frame = zjsonl(z, p63 + f"screening/frames/{safe_slug(slug)}.jsonl")
            mine = []
            for row in frame:
                if row["commit"] != commits[slug]:
                    raise ValueError(f"{slug}: the Exp63 frame is at another commit than the Exp65 checkout")
                if (row["file_path"], row["full_name"]) in used[slug]:
                    excluded[slug] += 1
                    continue
                mine.append(row)
            mine.sort(key=lambda r: selection_key(START_RANK_SEED, r["theorem_id"]))
            for rank, row in enumerate(mine):
                value = {k: row[k] for k in START_FIELDS}
                value.update({"kind": "start", "decl_name": row["full_name"], "rank": rank,
                              "rank_key": selection_key(START_RANK_SEED, row["theorem_id"]),
                              "root_id": f"start:{safe_slug(slug)}:{row['rid']}"})
                starts.append(value)
    if len({s["root_id"] for s in starts}) != len(starts):
        raise ValueError("two start candidates share a root id")
    by_theorem = {(s["slug"], s["file_path"], s["decl_name"]): s["root_id"] for s in starts}
    middles_by_start: dict[str, list[dict[str, Any]]] = defaultdict(list)
    with zipfile.ZipFile(paths["exp66_fix1"]) as z, z.open(p66 + "pool/pool.jsonl") as handle:
        for line in handle:
            e = json.loads(line)
            start_id = by_theorem.get((e["slug"], e["file_path"], e["decl_name"]))
            if start_id is None:
                continue
            if e["commit"] != commits[e["slug"]]:
                raise ValueError(f"{e['slug']}: an Exp66 pool step is at another commit")
            value = {k: e[k] for k in MIDDLE_FIELDS}
            value.update({"kind": "middle", "start_id": start_id,
                          "root_id": f"middle:{safe_slug(e['slug'])}:{e['rid']}"})
            middles_by_start[start_id].append(value)
    middles = []
    for s in starts:
        for rank, m in enumerate(sorted(middles_by_start.get(s["root_id"], []), key=lambda m: m["selection_key"])):
            middles.append(dict(m, rank=rank))
    if len({m["root_id"] for m in middles}) != len(middles):
        raise ValueError("two middle candidates share a root id")
    per_repo = Counter(s["slug"] for s in starts)
    pilot = sorted(per_repo, key=lambda slug: (-per_repo[slug], slug))[:PILOT_REPOSITORIES]
    write_once_jsonl(starts, root / "pool/starts.jsonl", "Exp73 start pool")
    write_once_jsonl(middles, root / "pool/middles.jsonl", "Exp73 middle pool")
    value = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION,
        "archives": {k: {"path": str(p), "sha256": ARCHIVES[k]["sha256"]} for k, p in paths.items()},
        "repositories": [r["slug"] for r in repositories], "pilot_repositories": pilot,
        "start_rank_seed": START_RANK_SEED, "middle_attempts": MIDDLE_ATTEMPTS,
        "starts": len(starts), "middles": len(middles),
        "starts_by_repository": {r["slug"]: per_repo.get(r["slug"], 0) for r in repositories},
        "excluded_used_theorems_by_repository": {r["slug"]: excluded.get(r["slug"], 0) for r in repositories},
        "theorems_with_middle_steps": len(middles_by_start),
        "files": {"starts.jsonl": file_sha256(root / "pool/starts.jsonl"),
                  "middles.jsonl": file_sha256(root / "pool/middles.jsonl")},
        "scientific_tactics_executed": 0,
    })
    atomic_json_dump(value, target)
    print(json.dumps({k: value[k] for k in ("starts", "middles", "theorems_with_middle_steps", "pilot_repositories",
                                            "starts_by_repository")}, indent=2))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--exp63", help="path of the Exp63 results archive")
    parser.add_argument("--exp65-fix1", dest="exp65_fix1", help="path of the Exp65 fix1 results archive")
    parser.add_argument("--exp66-fix1", dest="exp66_fix1", help="path of the Exp66 fix1 results archive")
    return parser.parse_args()


if __name__ == "__main__":
    build(parse_args())
