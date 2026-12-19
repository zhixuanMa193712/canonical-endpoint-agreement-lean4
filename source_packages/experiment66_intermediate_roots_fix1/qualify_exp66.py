"""Select the Exp66 roots from the frozen pool by replaying only the authored step.

Selection rule, per repository. The strata are filled in the order step 6 or
later, steps 3 to 5, step 2. Within a stratum the pool steps are taken in key
order; a step is skipped when its theorem already has a selected root, and is
selected when it qualifies, until the stratum's quota is reached. A step
qualifies when, in a fresh Lean process with an empty panel, the measurement
worker finds it, the pre-state equals the enumerated one, it starts from one
goal, and the authored step reproduces the original endpoint under the textual
and the structural representation. A stratum with too few qualifying steps is
recorded as short and is not filled from another stratum.

Steps are replayed in parallel waves, but the selection is the deterministic
rule above: replaying more steps than needed never changes which are selected.
After the strata, one spare per repository is the first qualifying step, in
key order over the whole pool, whose theorem has no selected root. The spares
are used only by the preflight pilot. No candidate tactic is executed here.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import threading
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from experiment66_protocol import (
    ARTIFACT_ROOT, DEFAULT_JOBS, DEFAULT_LEAN_TIMEOUT, FRAMES, PACKAGE_ROOT, PROTOCOL_VERSION,
    QUOTAS, SPARES_PER_REPOSITORY, STRATA, STRATUM_FILL_ORDER, assert_sealed, atomic_json_dump,
    deduplicated_panel, expected_alternatives, file_sha256, read_json, read_jsonl, safe_slug, seal,
)

LOCK = threading.Lock()
MAX_SPARE_EVALUATIONS = 24


def qualification_path(root: Path, entry: dict[str, Any]) -> Path:
    return root / "qualification/rows" / entry["frame"] / safe_slug(entry["slug"]) / f"{entry['rid']}.json"


def worker_input(root: Path, entry: dict[str, Any], project: str, config: str,
                 candidates: list[str]) -> dict[str, Any]:
    keys = ("frame", "slug", "commit", "file_path", "source_file_sha256", "decl_name", "theorem_id",
            "rid", "target_pos", "target_end_pos", "authored_tactic", "enumerated_root_state",
            "step", "stratum")
    return {**{k: entry[k] for k in keys}, "artifact_root": str(root), "project": project,
            "config_sha256": config, "candidates": candidates}


def run_worker(inp: dict[str, Any], inp_path: Path, out_path: Path, generated: Path,
               timeout: int) -> dict[str, Any] | None:
    atomic_json_dump(inp, inp_path)
    proc = subprocess.run([sys.executable, str(PACKAGE_ROOT / "experiment66_worker.py"),
                           "--input", str(inp_path), "--output", str(out_path),
                           "--generated-dir", str(generated), "--timeout", str(timeout)],
                          cwd=PACKAGE_ROOT, text=True, capture_output=True, timeout=timeout + 600)
    if not out_path.is_file():
        return {"worker_ok": False, "error_type": "worker_wrote_no_row",
                "stderr_tail": proc.stderr[-4000:]}
    return read_json(out_path)


def ineligibility(row: dict[str, Any]) -> str:
    if row.get("worker_ok") is True:
        return "qualified"
    if row.get("error_type"):
        return str(row["error_type"])
    for key, label in (("pre_goal_count", "pre_goal_count"), ("enumerated_state_match", "state_mismatch"),
                       ("authored_replay_ok", "authored_replay"), ("same_pre_state_all_branches", "pre_state")):
        value = row.get(key)
        if key == "pre_goal_count":
            if value != 1:
                return label
        elif value is not True:
            return label
    return "other"


class Qualifier:
    def __init__(self, root: Path, mapping: dict[str, str], pool: ThreadPoolExecutor, timeout: int):
        self.root, self.mapping, self.pool, self.timeout = root, mapping, pool, timeout
        self.evaluations = 0

    def one(self, entry: dict[str, Any]) -> dict[str, Any]:
        out = qualification_path(self.root, entry)
        if out.is_file():
            row = read_json(out)
            assert_sealed(row, f"qualification row {entry['rid']}")
            if row.get("theorem_id") == entry["theorem_id"] and row.get("candidate_order") == []:
                return row
            raise ValueError(f"qualification row identity changed: {entry['rid']}")
        inp = worker_input(self.root, entry, self.mapping[entry["slug"]], "qualification-authored-only", [])
        row = run_worker(inp, out.with_name(out.name + ".input.json"), out,
                         self.root / "generated", self.timeout)
        with LOCK:
            self.evaluations += 1
        return row

    def wave(self, entries: list[dict[str, Any]], cache: dict[str, dict[str, Any]]) -> None:
        todo = [e for e in entries if e["rid"] not in cache]
        for entry, row in zip(todo, self.pool.map(self.one, todo)):
            cache[entry["rid"]] = row


def select_repository(q: Qualifier, repo: dict[str, Any], entries: list[dict[str, Any]]) -> dict[str, Any]:
    frame = repo["frame"]
    by_stratum = {s: [e for e in entries if e["stratum"] == s] for s in STRATA}
    cache: dict[str, dict[str, Any]] = {}
    used: set[str] = set()
    selected: dict[str, list[dict[str, Any]]] = {s: [] for s in STRATA}
    report: dict[str, Any] = {}
    for stratum in STRATUM_FILL_ORDER:
        quota = QUOTAS[frame][stratum]
        order = by_stratum[stratum]
        i = 0
        while len(selected[stratum]) < quota and i < len(order):
            need = quota - len(selected[stratum])
            width = max(2 * need, need + 2)
            batch, j = [], i
            while j < len(order) and len(batch) < width:
                if order[j]["theorem_key"] not in used:
                    batch.append(order[j])
                j += 1
            q.wave(batch, cache)
            while i < j and len(selected[stratum]) < quota:
                entry = order[i]
                i += 1
                if entry["theorem_key"] in used:
                    continue
                if cache[entry["rid"]].get("worker_ok") is True:
                    selected[stratum].append(entry)
                    used.add(entry["theorem_key"])
        reasons = Counter(ineligibility(cache[e["rid"]]) for e in order if e["rid"] in cache)
        report[stratum] = {"quota": quota, "selected": len(selected[stratum]),
                           "shortfall": quota - len(selected[stratum]), "pool_steps": len(order),
                           "replayed": sum(e["rid"] in cache for e in order),
                           "replay_outcomes": dict(sorted(reasons.items()))}
    chosen = {e["rid"] for s in STRATA for e in selected[s]}
    merged = sorted((e for e in entries if e["rid"] not in chosen), key=lambda e: e["selection_key"])
    spares: list[dict[str, Any]] = []
    tried = 0
    position = 0
    while len(spares) < SPARES_PER_REPOSITORY and position < len(merged) and tried < MAX_SPARE_EVALUATIONS:
        batch = []
        while position < len(merged) and len(batch) < 4:
            entry = merged[position]
            position += 1
            if entry["theorem_key"] not in used:
                batch.append(entry)
        tried += sum(e["rid"] not in cache for e in batch)
        q.wave(batch, cache)
        for entry in batch:
            if len(spares) < SPARES_PER_REPOSITORY and entry["theorem_key"] not in used \
                    and cache[entry["rid"]].get("worker_ok") is True:
                spares.append(entry)
                used.add(entry["theorem_key"])
    return {"selected": selected, "spares": spares, "report": report,
            "replayed": len(cache), "qualification_rows": {rid: row.get("record_sha256") for rid, row in cache.items()}}


def frame_root(entry: dict[str, Any], row_sha: str | None) -> dict[str, Any]:
    keys = ("frame", "rid", "slug", "commit", "file_path", "source_file_sha256", "decl_name",
            "theorem_id", "theorem_key", "target_pos", "target_end_pos", "authored_tactic",
            "enumerated_root_state", "step", "stratum", "selection_key", "command_index", "tactic_kind")
    root = {k: entry[k] for k in keys}
    root["candidates"] = expected_alternatives(entry["authored_tactic"])
    root["deduplicated_candidates"] = deduplicated_panel(root["candidates"])
    root["root_id"] = f"{entry['frame']}:{entry['rid']}"
    root["qualification_row_sha256"] = row_sha
    return root


def qualify(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    receipt_path = root / "frame/frame_receipt.json"
    if receipt_path.exists():
        raise FileExistsError(f"frame already frozen: {receipt_path}")
    pool_receipt = read_json(root / "pool/receipt.json")
    assert_sealed(pool_receipt, "pool receipt")
    if file_sha256(root / "pool/pool.jsonl") != pool_receipt["pool_sha256"]:
        raise ValueError("pool changed after it was frozen")
    pool_rows = read_jsonl(root / "pool/pool.jsonl")
    mapping = read_json(root / "environment/checkout_map.json")["repositories"]
    repositories = sorted(read_json(root / "frame/repositories.json"),
                          key=lambda r: (FRAMES.index(r["frame"]), r["slug"]))
    by_repo: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for entry in pool_rows:
        by_repo[entry["slug"]].append(entry)
    results: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=args.jobs) as workers, \
            ThreadPoolExecutor(max_workers=len(repositories) or 1) as repos:
        q = Qualifier(root, mapping, workers, args.timeout)
        futures = {}
        for repo in repositories:
            if repo["slug"] in mapping:
                futures[repo["slug"]] = repos.submit(select_repository, q, repo, by_repo.get(repo["slug"], []))
        for repo in repositories:
            slug = repo["slug"]
            if slug in futures:
                results[slug] = futures[slug].result()
            else:
                results[slug] = {"selected": {s: [] for s in STRATA}, "spares": [], "replayed": 0,
                                 "qualification_rows": {},
                                 "report": {s: {"quota": QUOTAS[repo["frame"]][s], "selected": 0,
                                                "shortfall": QUOTAS[repo["frame"]][s], "pool_steps": 0,
                                                "replayed": 0, "replay_outcomes": {},
                                                "note": "checkout not verified"} for s in STRATA}}
            res = results[slug]
            print(f"EXP66-QUALIFY {slug} " + " ".join(
                f"{s}={res['report'][s]['selected']}/{res['report'][s]['quota']}" for s in STRATA)
                + f" replayed={res['replayed']} spares={len(res['spares'])}", flush=True)
    roots, spares, selection = [], [], []
    for repo in repositories:
        res = results[repo["slug"]]
        shas = res["qualification_rows"]
        for stratum in STRATA:
            for entry in sorted(res["selected"][stratum], key=lambda e: e["selection_key"]):
                roots.append(frame_root(entry, shas.get(entry["rid"])))
        for entry in res["spares"]:
            spares.append(frame_root(entry, shas.get(entry["rid"])))
        selection.append({"slug": repo["slug"], "frame": repo["frame"], "strata": res["report"],
                          "replayed": res["replayed"], "spares": len(res["spares"])})
    roots = [dict(r, frame_index=i) for i, r in enumerate(roots)]
    if len({r["root_id"] for r in roots + spares}) != len(roots) + len(spares):
        raise ValueError("duplicate root identifiers")
    if len({r["theorem_key"] for r in roots}) != len(roots):
        raise ValueError("a theorem contributes more than one root")
    atomic_json_dump(roots, root / "frame/roots.json")
    atomic_json_dump(spares, root / "frame/spares.json")
    atomic_json_dump(selection, root / "frame/selection.json")
    counts = {frame: {s: sum(r["frame"] == frame and r["stratum"] == s for r in roots) for s in STRATA}
              for frame in FRAMES}
    planned = {frame: {s: QUOTAS[frame][s] * sum(r["frame"] == frame for r in repositories) for s in STRATA}
               for frame in FRAMES}
    value = seal({
        "version": 1, "protocol_version": PROTOCOL_VERSION,
        "pool_receipt_sha256": file_sha256(root / "pool/receipt.json"),
        "rule": __doc__,
        "roots": len(roots), "roots_by_frame_and_stratum": counts, "planned_by_frame_and_stratum": planned,
        "spares": len(spares), "replays": sum(r["replayed"] for r in results.values()),
        "files": {name: file_sha256(root / "frame" / name)
                  for name in ("repositories.json", "roots.json", "spares.json", "selection.json")},
        "scientific_candidate_tactics_executed": 0,
    })
    atomic_json_dump(value, receipt_path)
    print(json.dumps({k: value[k] for k in ("roots", "roots_by_frame_and_stratum",
                                            "planned_by_frame_and_stratum", "spares", "replays")}, indent=2))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--jobs", type=int, default=DEFAULT_JOBS)
    parser.add_argument("--timeout", type=int, default=DEFAULT_LEAN_TIMEOUT)
    return parser.parse_args()


if __name__ == "__main__":
    qualify(parse_args())
