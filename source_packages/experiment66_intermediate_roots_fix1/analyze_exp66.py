"""Prespecified analysis of Exp66 (frozen with the protocol).

Reads the sealed Exp66 rows and the Exp65 rows of the exported Exp65 results,
and writes analysis/summary.json. Witnesses, views, labels and criteria are
those of Exp65; the comparison follows ANALYSIS_PLAN in freeze_exp66.py.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, stdev
from typing import Any, Callable

from experiment66_protocol import (
    ARTIFACT_ROOT, BOOTSTRAP_REPLICATES, BOOTSTRAP_SEED, FRAMES, MZX_ROOT, PROTOCOL_VERSION,
    STRATA, assert_sealed, atomic_json_dump, atomic_jsonl_dump, deduplicated_panel, file_sha256,
    implementation_group, read_json, safe_slug, seal, tactic_head, validate_locks,
)

CRITERIA = ("strict", "lenient")
VIEWS = ("full", "dedup")
REPRESENTATIONS = ("text", "struct")
METRICS = ("nonterminal", "positive")
LABELS: dict[str, Callable[[str], str]] = {"head": tactic_head, "implementation": implementation_group}
T_975_DF3 = 3.182446305284263


# --- witness, exactly as in the Exp65 analysis --------------------------------

def branch_view(branch: dict[str, Any], criterion: str) -> tuple[bool, dict[str, Any] | None]:
    if criterion == "strict":
        return branch["strict_success"], branch["strict"].get("endpoint")
    return branch["lenient"]["executable"], branch["lenient"].get("endpoint")


def root_eligible(row: dict[str, Any], criterion: str) -> bool:
    if criterion == "strict":
        return row.get("strict_evaluable") is True
    return row.get("worker_ok") is True


def panel(row: dict[str, Any], view: str) -> list[str]:
    order = row["candidate_order"]
    return deduplicated_panel(order) if view == "dedup" else list(order)


def witness(row: dict[str, Any], criterion: str, view: str, rep: str, label: str) -> tuple[bool, bool]:
    """(positive, nonterminal positive) at one root."""
    allowed = set(panel(row, view))
    initial = row["initial_endpoint"][f"key_{rep}"]
    groups: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for branch in row["branches"]:
        if branch["tactic"] not in allowed:
            continue
        ok, end = branch_view(branch, criterion)
        if not ok or end is None or end[f"key_{rep}"] == initial:
            continue
        groups[end[f"key_{rep}"]].append((LABELS[label](branch["tactic"]), end["goal_count"]))
    positive = nonterminal = False
    for members in groups.values():
        if len({lab for lab, _ in members}) >= 2:
            positive = True
            if members[0][1] > 0:
                nonterminal = True
    return positive, nonterminal


# --- loading --------------------------------------------------------------------

def load_middle(root: Path) -> list[dict[str, Any]]:
    rows = []
    for r in read_json(root / "frame/roots.json"):
        path = root / "execution/rows" / r["frame"] / safe_slug(r["slug"]) / f"{r['rid']}.json"
        if path.is_file():
            row = read_json(path)
            assert_sealed(row, f"row {r['root_id']}")
            if row["theorem_id"] != r["theorem_id"] or row["candidate_order"] != r["candidates"]:
                raise ValueError(f"row identity changed: {r['root_id']}")
        else:
            row = {"theorem_id": r["theorem_id"], "worker_ok": False, "strict_evaluable": False,
                   "missing": True, "branches": [], "candidate_order": r["candidates"]}
        row["_root"] = r
        rows.append(row)
    return rows


def locate_exp65_results(explicit: str | None, spec: dict[str, Any]) -> Path:
    """The start-arm archive frozen in the protocol (for fix1, the Exp65 fix1 export)."""
    candidates = [Path(explicit)] if explicit else [
        MZX_ROOT / "exports" / spec["name"], MZX_ROOT / spec["name"]]
    for path in candidates:
        if path.is_file():
            if file_sha256(path) != spec["sha256"]:
                raise ValueError(f"Exp65 results archive hash mismatch: {path}")
            return path.resolve()
    raise FileNotFoundError(f"Exp65 results not found; pass --exp65-results. Tried: {candidates}")


def load_start(archive_path: Path, prefix: str) -> list[dict[str, Any]]:
    rows = []
    with zipfile.ZipFile(archive_path) as archive:
        names = set(archive.namelist())
        for r in json.loads(archive.read(prefix + "frame/roots.json").decode("utf-8")):
            name = prefix + f"execution/rows/{r['frame']}/{safe_slug(r['slug'])}/{r['rid']}.json"
            if name in names:
                row = json.loads(archive.read(name).decode("utf-8"))
                assert_sealed(row, f"Exp65 row {r['root_id']}")
            else:
                row = {"worker_ok": False, "strict_evaluable": False, "missing": True, "branches": [],
                       "candidate_order": r["candidates"]}
            row["_root"] = r
            rows.append(row)
    return rows


def at_start(row: dict[str, Any]) -> bool:
    return (row.get("position") or {}).get("theoremStart") is True


# --- cells and the joint bootstrap ---------------------------------------------

def arm_entries(rows: list[dict[str, Any]], criterion: str, view: str, rep: str, label: str,
                metric: str, include: Callable[[dict[str, Any]], bool]) -> dict[str, list[tuple[bool, int]]]:
    """slug -> (eligible, value) over every row of the arm's source, in order."""
    out: dict[str, list[tuple[bool, int]]] = defaultdict(list)
    for row in rows:
        slug = row["_root"]["slug"]
        eligible = include(row) and root_eligible(row, criterion)
        value = 0
        if eligible:
            p, n = witness(row, criterion, view, rep, label)
            value = int(n if metric == "nonterminal" else p)
        out[slug].append((eligible, value))
    return out


def rates(entries: dict[str, list[tuple[bool, int]]]) -> dict[str, float]:
    out = {}
    for slug, items in entries.items():
        values = [v for e, v in items if e]
        if values:
            out[slug] = sum(values) / len(values)
    return out


def counts(entries: dict[str, list[tuple[bool, int]]]) -> dict[str, int]:
    return {"roots": sum(e for items in entries.values() for e, _ in items),
            "count": sum(v for items in entries.values() for e, v in items if e)}


def difference(middle: dict[str, list[tuple[bool, int]]], start: dict[str, list[tuple[bool, int]]]
               ) -> tuple[float | None, dict[str, float]]:
    rm, rs = rates(middle), rates(start)
    per_repo = {s: rm[s] - rs[s] for s in sorted(rm) if s in rs}
    return (mean(per_repo.values()) if per_repo else None), per_repo


def joint_bootstrap(cells: dict[str, tuple[dict, dict]], seed: int, replicates: int) -> dict[str, list[float]]:
    """Repositories resampled jointly for both arms; roots resampled within each repository and arm.
    The same indices are shared by every cell."""
    names = sorted(cells)
    slugs = sorted({s for m, st in cells.values() for s in list(m) + list(st)})
    size_m = {s: max(len(cells[n][0].get(s, [])) for n in names) for s in slugs}
    size_s = {s: max(len(cells[n][1].get(s, [])) for n in names) for s in slugs}
    rng = random.Random(seed)
    draws: dict[str, list[float]] = {n: [] for n in names}
    for _ in range(replicates):
        picks = []
        for _ in slugs:
            s = rng.choice(slugs)
            picks.append((s, [rng.randrange(size_m[s]) for _ in range(size_m[s])],
                          [rng.randrange(size_s[s]) for _ in range(size_s[s])]))
        for n in names:
            middle, start = cells[n]
            diffs = []
            for s, im, ist in picks:
                me, se = middle.get(s, []), start.get(s, [])
                mv = [me[i][1] for i in im if me[i][0]]
                sv = [se[i][1] for i in ist if se[i][0]]
                if mv and sv:
                    diffs.append(sum(mv) / len(mv) - sum(sv) / len(sv))
            draws[n].append(mean(diffs) if diffs else float("nan"))
    return draws


def interval(values: list[float]) -> list[float] | None:
    xs = sorted(v for v in values if not math.isnan(v))
    if not xs:
        return None
    return [xs[min(len(xs) - 1, int(0.025 * len(xs)))], xs[min(len(xs) - 1, int(0.975 * len(xs)))]]


def wants_interval(name: str) -> bool:
    """Intervals for every head-label middle-start cell and for the strict stratum cells."""
    arms, criterion, _view, _rep, label, _metric = name.split("|")
    if label != "head":
        return False
    if arms == "middle-start":
        return True
    return arms.startswith("middle_step") and arms.endswith("-start") and criterion == "strict"


def frame_analysis(middle: list[dict[str, Any]], start: list[dict[str, Any]], frame: str,
                   replicates: int) -> dict[str, Any]:
    middle = [r for r in middle if r["_root"]["frame"] == frame]
    start = [r for r in start if r["_root"]["frame"] == frame]
    out: dict[str, Any] = {
        "middle_roots": len(middle),
        "middle_rows_present": sum(not r.get("missing") for r in middle),
        "middle_lenient_evaluable": sum(r.get("worker_ok") is True for r in middle),
        "middle_strict_evaluable": sum(r.get("strict_evaluable") is True for r in middle),
        "middle_env_before_fallback": sum(r.get("worker_ok") is True and r.get("env_before_available") is False
                                          for r in middle),
        "middle_by_stratum": {s: sum(r["_root"]["stratum"] == s for r in middle) for s in STRATA},
        "start_roots_at_theorem_start": sum(r.get("worker_ok") is True and at_start(r) for r in start),
        "start_roots_all": len(start),
        "repositories_with_middle_roots": len({r["_root"]["slug"] for r in middle}),
    }
    arms_middle = {"middle": lambda r: True,
                   **{f"middle_{s}": (lambda s: lambda r: r["_root"]["stratum"] == s)(s) for s in STRATA},
                   "middle_without_env_fallback": lambda r: r.get("env_before_available") is True}
    arms_start = {"start": at_start, "start_all": lambda r: True}
    cells, table = {}, []
    for criterion in CRITERIA:
        for view in VIEWS:
            for rep in REPRESENTATIONS:
                for label in LABELS:
                    for metric in METRICS:
                        entries = {name: arm_entries(middle, criterion, view, rep, label, metric, inc)
                                   for name, inc in arms_middle.items()}
                        entries.update({name: arm_entries(start, criterion, view, rep, label, metric, inc)
                                        for name, inc in arms_start.items()})
                        key = f"{criterion}|{view}|{rep}|{label}|{metric}"
                        for arm, value in entries.items():
                            c = counts(value)
                            r = rates(value)
                            table.append({"arm": arm, "criterion": criterion, "view": view, "representation": rep,
                                          "label": label, "metric": metric, **c,
                                          "macro_mean": mean(r.values()) if r else None})
                        comparisons = [("middle", "start")]
                        if label == "head":
                            comparisons += [(f"middle_{s}", "start") for s in STRATA]
                            comparisons += [("middle", "start_all"), ("middle_without_env_fallback", "start")]
                        for m_arm, s_arm in comparisons:
                            cells[f"{m_arm}-{s_arm}|{key}"] = (entries[m_arm], entries[s_arm])
    out["cells"] = table
    bootstrap_names = [n for n in sorted(cells) if wants_interval(n)]
    draws = joint_bootstrap({n: cells[n] for n in bootstrap_names},
                            BOOTSTRAP_SEED + FRAMES.index(frame), replicates)
    differences = []
    for name in sorted(cells):
        point, per_repo = difference(*cells[name])
        arms, criterion, view, rep, label, metric = name.split("|")
        item = {"comparison": arms, "criterion": criterion, "view": view, "representation": rep,
                "label": label, "metric": metric, "difference": point, "repositories": len(per_repo),
                "per_repository": per_repo,
                "interval_95": interval(draws[name]) if name in draws else None}
        if frame == "case_series" and len(per_repo) >= 2:
            vals = list(per_repo.values())
            half = T_975_DF3 * stdev(vals) / math.sqrt(len(vals))
            item["t_interval"] = [mean(vals) - half, mean(vals) + half]
        if arms == "middle-start" and criterion == "strict" and label == "head" and frame == "strict_frame":
            item["leave_one_repository_out"] = {
                s: mean(v for k, v in per_repo.items() if k != s) for s in per_repo if len(per_repo) > 1}
        differences.append(item)
    out["differences"] = differences
    out.update(descriptives(middle))
    return out


def descriptives(rows: list[dict[str, Any]]) -> dict[str, Any]:
    heads = Counter(tactic_head(r["_root"]["authored_tactic"]) for r in rows)
    reasons: dict[str, Counter] = defaultdict(Counter)
    exact = Counter()
    goals_after = Counter()
    for row in rows:
        if row.get("worker_ok") is not True:
            continue
        goals_after[min(row["original_authored_endpoint"]["goal_count"], 3)] += 1
        for branch in [row["authored"], *row["branches"]]:
            tactic = "<authored>" if branch["source"] == "authored" else branch["tactic"]
            if branch["lenient"]["executable"]:
                reasons[tactic][branch["strict_failure_reason"] or "strict_success"] += 1
            if tactic == "exact?" and row.get("strict_evaluable") is True:
                exact["attempts"] += 1
                exact["lenient_success"] += int(branch["lenient"]["executable"])
                exact["strict_success"] += int(branch["strict_success"])
    return {"authored_heads": dict(heads.most_common(25)),
            "authored_goals_after_capped_at_3": {str(k): v for k, v in sorted(goals_after.items())},
            "strict_failure_reasons_by_program": {t: dict(c) for t, c in sorted(reasons.items())},
            "exact_question_mark": dict(exact)}


def analyze(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    protocol = read_json(root / "frozen/protocol.json")
    assert_sealed(protocol, "Exp66 protocol")
    if not args.skip_lock_check:
        validate_locks(protocol)
    start_spec = protocol["start_arm_results"]
    archive = locate_exp65_results(args.exp65_results, start_spec)
    middle = load_middle(root)
    start = load_start(archive, start_spec["prefix"])
    value: dict[str, Any] = {"version": 1, "protocol_version": PROTOCOL_VERSION,
                             "protocol_sha256": file_sha256(root / "frozen/protocol.json"),
                             "exp65_results_sha256": start_spec["sha256"],
                             "exp65_results_name": start_spec["name"],
                             "bootstrap": {"seed": BOOTSTRAP_SEED, "replicates": args.replicates}}
    for frame in FRAMES:
        value[frame] = frame_analysis(middle, start, frame, args.replicates)
    table = []
    for row in middle:
        r = row["_root"]
        entry = {"root_id": r["root_id"], "frame": r["frame"], "slug": r["slug"], "stratum": r["stratum"],
                 "step": r["step"], "worker_ok": row.get("worker_ok"), "strict_evaluable": row.get("strict_evaluable"),
                 "env_before_available": row.get("env_before_available")}
        if row.get("worker_ok"):
            for criterion in CRITERIA:
                for view in VIEWS:
                    for rep in REPRESENTATIONS:
                        p, n = witness(row, criterion, view, rep, "head")
                        entry[f"{criterion}|{view}|{rep}"] = [int(p), int(n)]
        table.append(entry)
    atomic_jsonl_dump(table, root / "analysis/root_table.jsonl")
    value["root_table_sha256"] = file_sha256(root / "analysis/root_table.jsonl")
    atomic_json_dump(seal(value), root / "analysis/summary.json")
    for frame in FRAMES:
        f = value[frame]
        print(json.dumps({"frame": frame, **{k: f[k] for k in (
            "middle_roots", "middle_lenient_evaluable", "middle_strict_evaluable", "middle_env_before_fallback",
            "start_roots_at_theorem_start")}}))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--exp65-results")
    parser.add_argument("--replicates", type=int, default=BOOTSTRAP_REPLICATES)
    parser.add_argument("--skip-lock-check", action="store_true",
                        help="development only; the formal analysis checks the code locks")
    return parser.parse_args()


if __name__ == "__main__":
    analyze(parse_args())
