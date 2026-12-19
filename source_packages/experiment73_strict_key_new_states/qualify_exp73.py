"""Qualify Exp73 roots in rank order: open each candidate root in Lean and replay its authored step.

A root qualifies when, in a fresh Lean process with the Exp69 worker and no other tactic:
- its target is found and starts from exactly one goal;
- the authored step succeeds under the strict rule of Exp65;
- the state it reaches equals the state recorded for the original proof under the strict
  comparison (corrected text and structure).

Theorem starts are tried in the order of the pool, repository by repository, until a
repository has enough qualified theorems (its pilot theorems plus --starts) or no candidate is
left. For every theorem that will be used, its middle steps are tried in the Exp66 order until
one qualifies, at most 3. Work goes in rounds; each round runs in parallel and only what the
earlier rounds left undecided. The command can be rerun, also with a larger --starts (at most
24, before the formal freeze); finished roots are kept. No candidate tactic runs here.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from experiment73_protocol import (
    ARTIFACT_ROOT, DEFAULT_JOBS, MAX_STARTS_PER_REPOSITORY, MIDDLE_ATTEMPTS, PILOT_STARTS, PROTOCOL_VERSION,
    QUALIFY_TIMEOUT, ROOT_FIELDS, STARTS_PER_REPOSITORY, VERSION, assert_sealed, atomic_json_dump,
    atomic_jsonl_dump, file_sha256, json_sha256, read_json, read_jsonl, sealed_receipt, seal,
)
from experiment73_runner import job_paths, run_jobs


def job_id(root_id: str) -> str:
    return json_sha256(["qualify", root_id])[:24]


def assess(row: dict[str, Any] | None) -> tuple[bool, str | None]:
    if row is None:
        return False, "no_row"
    if row.get("error_type") == "source_identity_mismatch":
        return False, "source_identity_mismatch"
    root = row.get("root") or {}
    if root.get("targetFound") is not True:
        return False, "target_not_found" if row.get("root") else (row.get("error_type") or "no_root_line")
    if row.get("worker_ok") is not True:
        return False, row.get("error_type") or "worker_failed"
    if root.get("preGoalCount") != 1:
        return False, "not_one_goal"
    authored = root.get("authored") or {}
    if not authored.get("ok"):
        return False, "authored_not_strict"
    if (authored.get("endpoint") or {}).get("key_strict") != (root.get("original") or {}).get("key_strict"):
        return False, "authored_endpoint_differs"
    return True, None


class State:
    """What the rows on disk say about every candidate."""

    def __init__(self, root: Path, starts: list[dict[str, Any]], middles: list[dict[str, Any]]):
        self.base = root / "qualification"
        self.starts: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for s in starts:
            self.starts[s["slug"]].append(s)
        self.middles: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for m in middles:
            self.middles[m["start_id"]].append(m)

    def outcome(self, candidate: dict[str, Any]) -> tuple[bool, bool, str | None, dict[str, Any] | None]:
        """(tried, qualified, reason, row)."""
        p = job_paths(self.base, job_id(candidate["root_id"]))
        if p["rows"].is_file():
            row = read_json(p["rows"])
            assert_sealed(row, f"Exp73 qualification row {candidate['root_id']}")
            ok, reason = assess(row)
            return True, ok, reason, row
        if p["interrupted"].is_file():
            return True, False, "interrupted", None
        return False, False, None, None

    def used_starts(self, slug: str, need: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]], bool]:
        """(qualified starts that will be used, untried starts to try next, exhausted)."""
        chosen, todo = [], []
        for s in self.starts.get(slug, []):
            if len(chosen) + len(todo) >= need:
                break
            tried, ok, _, _ = self.outcome(s)
            if not tried:
                todo.append(s)
            elif ok:
                chosen.append(s)
        exhausted = len(chosen) < need and not todo
        return chosen, todo, exhausted

    def middle_status(self, start_id: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """(qualified middle, middle to try next)."""
        for m in self.middles.get(start_id, [])[:MIDDLE_ATTEMPTS]:
            tried, ok, _, _ = self.outcome(m)
            if not tried:
                return None, m
            if ok:
                return m, None
        return None, None


def make_job(candidate: dict[str, Any], mapping: dict[str, str]) -> dict[str, Any]:
    r = dict(candidate, project=mapping[candidate["slug"]])
    return {"job_id": job_id(candidate["root_id"]), "root_id": candidate["root_id"], "order": "forward",
            "root": {k: r[k] for k in ROOT_FIELDS}, "branches": []}


def qualify(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    if not 1 <= args.starts <= MAX_STARTS_PER_REPOSITORY:
        raise ValueError(f"--starts must be between 1 and {MAX_STARTS_PER_REPOSITORY}")
    pool = sealed_receipt(root / "pool/receipt.json", "Exp73 pool")
    preparation = read_json(root / "environment/preparation.json")
    assert_sealed(preparation, "Exp73 checkout verification")
    mapping = read_json(root / "environment/checkout_map.json")["repositories"]
    if file_sha256(root / "environment/checkout_map.json") != preparation["checkout_map_sha256"]:
        raise ValueError("the checkout map changed after the verification")
    starts, middles = read_jsonl(root / "pool/starts.jsonl"), read_jsonl(root / "pool/middles.jsonl")
    starts = [s for s in starts if s["slug"] in mapping]
    state = State(root, starts, middles)
    pilot = set(pool["pilot_repositories"])
    need = {slug: args.starts + (PILOT_STARTS if slug in pilot else 0) for slug in pool["repositories"]}
    config = json_sha256([file_sha256(root / "pool/receipt.json"), preparation["checkout_map_sha256"]])
    rounds = 0
    while True:
        todo: list[dict[str, Any]] = []
        for slug in pool["repositories"]:
            if slug not in mapping:
                continue
            chosen, untried, _ = state.used_starts(slug, need[slug])
            todo += untried
            for s in chosen:
                _, nxt = state.middle_status(s["root_id"])
                if nxt is not None:
                    todo.append(nxt)
        if not todo:
            break
        rounds += 1
        jobs = [make_job(c, mapping) for c in todo]

        def make_input(job: dict[str, Any]) -> dict[str, Any]:
            return {"job_id": job["job_id"], "stage": "qualify", "kind": "qualify", "order": "forward",
                    "artifact_root": str(root), "root": job["root"], "branches": [], "config_sha256": config}

        run_jobs(root / "qualification", jobs, make_input, args.jobs, args.timeout,
                 root / "logs" / "qualify.log", f"EXP73-QUALIFY-R{rounds}")
    rows, reasons, repos = [], Counter(), {}
    for slug in pool["repositories"]:
        chosen, _, exhausted = state.used_starts(slug, need[slug]) if slug in mapping else ([], [], True)
        tried_starts = 0
        for s in state.starts.get(slug, []):
            tried, ok, reason, row = state.outcome(s)
            if not tried:
                break
            tried_starts += 1
            reasons[("start", reason or "qualified")] += 1
            rows.append(summary_row(s, ok, reason, row, state))
        with_middle = 0
        for s in chosen:
            m, _ = state.middle_status(s["root_id"])
            with_middle += m is not None
            for c in state.middles.get(s["root_id"], [])[:MIDDLE_ATTEMPTS]:
                tried, ok, reason, row = state.outcome(c)
                if tried:
                    reasons[("middle", reason or "qualified")] += 1
                    rows.append(summary_row(c, ok, reason, row, state))
        repos[slug] = {"checkout": slug in mapping, "needed": need[slug], "starts_tried": tried_starts,
                       "starts_qualified_used": len(chosen), "with_middle": with_middle, "exhausted": exhausted}
    atomic_jsonl_dump(rows, root / "qualification/roots.jsonl")
    value = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION, "starts_per_repository": args.starts,
        "pilot_starts": PILOT_STARTS, "pool_receipt_sha256": file_sha256(root / "pool/receipt.json"),
        "checkout_map_sha256": preparation["checkout_map_sha256"], "rounds_this_run": rounds,
        "repositories": repos, "reasons": {f"{k}:{r}": n for (k, r), n in sorted(reasons.items())},
        "roots_sha256": file_sha256(root / "qualification/roots.jsonl"),
        "starts_qualified": sum(r["starts_qualified_used"] for r in repos.values()),
        "middles_qualified": sum(r["with_middle"] for r in repos.values()),
        "complete": True, "scientific_tactics_executed": 0,
    })
    atomic_json_dump(value, root / "qualification/summary.json")
    print(json.dumps({k: value[k] for k in ("starts_per_repository", "starts_qualified", "middles_qualified",
                                            "reasons")}, indent=2))
    return value


def summary_row(c: dict[str, Any], ok: bool, reason: str | None, row: dict[str, Any] | None,
                state: State) -> dict[str, Any]:
    out = {"root_id": c["root_id"], "kind": c["kind"], "slug": c["slug"], "rank": c["rank"],
           "start_id": c.get("start_id"), "qualified": ok, "reason": reason, "job_id": job_id(c["root_id"]),
           "row_sha256": (row or {}).get("record_sha256")}
    if ok and row is not None:
        r = row["root"]
        theorem_start = (r.get("position") or {}).get("theoremStart") is True
        out.update({"arm": "middle" if c["kind"] == "middle" else ("start" if theorem_start else "other"),
                    "position": r.get("position"), "env_mode": r.get("envMode"), "initial": r["initial"],
                    "original": r["original"]})
    return out


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--starts", type=int, default=STARTS_PER_REPOSITORY,
                        help="formal theorem starts per repository (default 16, at most 24)")
    parser.add_argument("--jobs", type=int, default=DEFAULT_JOBS)
    parser.add_argument("--timeout", type=int, default=QUALIFY_TIMEOUT)
    return parser.parse_args()


if __name__ == "__main__":
    qualify(parse_args())
