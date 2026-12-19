"""Prespecified analysis of Exp65 (frozen with the protocol).

Reads the sealed root rows and writes analysis/summary.json. Witnesses, views,
labels, criteria, and intervals follow ANALYSIS_PLAN in freeze_exp65.py.
"""
from __future__ import annotations

import argparse
import json
import math
import random
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, stdev
from typing import Any, Callable, Iterable

from experiment65_protocol import (
    ARTIFACT_ROOT, BOOTSTRAP_REPLICATES, BOOTSTRAP_SEED, PROTOCOL_VERSION, assert_sealed,
    atomic_json_dump, atomic_jsonl_dump, deduplicated_panel, file_sha256, implementation_group,
    read_json, safe_slug, seal, tactic_head, validate_locks,
)

CRITERIA = ("lenient", "strict", "strict_all", "audit_clean")
VIEWS = ("full", "dedup", "full_no_exact")
REPRESENTATIONS = ("text", "struct", "raw")
LABELS: dict[str, Callable[[str], str]] = {"head": tactic_head, "implementation": implementation_group}
T_975_DF3 = 3.182446305284263


def audit_clean(branch: dict[str, Any]) -> bool:
    audit = branch["audit"]
    return bool(branch["lenient"]["executable"]
                and audit.get("threw") is False
                and audit.get("selfReference") is False
                and audit.get("recursiveSelfUse") is False
                and audit.get("proofHasSorry") is False
                and int(audit.get("errorMessages") or 0) == 0)


def branch_view(branch: dict[str, Any], criterion: str) -> tuple[bool, dict[str, Any] | None]:
    """(succeeds, endpoint) of one branch under a criterion."""
    if criterion in ("strict", "strict_all"):
        return branch["strict_success"], branch["strict"].get("endpoint")
    if criterion == "audit_clean":
        return audit_clean(branch), branch["lenient"].get("endpoint")
    return branch["lenient"]["executable"], branch["lenient"].get("endpoint")


def root_eligible(row: dict[str, Any], criterion: str) -> bool:
    if criterion == "strict":
        return row.get("strict_evaluable") is True
    return row.get("worker_ok") is True


def panel(row: dict[str, Any], view: str) -> list[str]:
    order = row["candidate_order"]
    if view == "dedup":
        return deduplicated_panel(order)
    if view == "full_no_exact":
        return [t for t in order if t != "exact?"]
    return list(order)


def witness(row: dict[str, Any], criterion: str, view: str, rep: str, label: str) -> tuple[bool, bool]:
    """(positive, nonterminal positive) at one root."""
    if criterion == "strict_all" and row.get("strict_evaluable") is not True:
        return False, False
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


def row_path(root: Path, r: dict[str, Any]) -> Path:
    return root / "execution/rows" / r["frame"] / safe_slug(r["slug"]) / f"{r['rid']}.json"


def load_rows(root: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    frame_roots = read_json(root / "frame/roots.json")
    rows = []
    for r in frame_roots:
        path = row_path(root, r)
        if path.is_file():
            row = read_json(path)
            assert_sealed(row, f"row {r['root_id']}")
            if row["theorem_id"] != r["theorem_id"] or row["candidate_order"] != r["candidates"]:
                raise ValueError(f"row identity changed: {r['root_id']}")
        else:
            row = {"theorem_id": r["theorem_id"], "worker_ok": False, "strict_evaluable": False,
                   "missing": True, "branches": [], "candidate_order": r["candidates"]}
        row["_frame_root"] = r
        rows.append(row)
    return frame_roots, rows


def macro(values_by_repo: dict[str, list[int]]) -> float | None:
    rates = [sum(v) / len(v) for v in values_by_repo.values() if v]
    return mean(rates) if rates else None


def two_level_bootstrap(cells: dict[str, dict[str, list[tuple[bool, int]]]], seed: int,
                        replicates: int) -> dict[str, list[float]]:
    """Shared resampling indices across cells: repositories, then roots within them.

    cells[name][slug] is the list over the repository's roots of (eligible, value).
    """
    names = sorted(cells)
    slugs = sorted({s for c in cells.values() for s in c})
    rng = random.Random(seed)
    sizes = {s: max(len(cells[n].get(s, [])) for n in names) for s in slugs}
    draws: dict[str, list[float]] = {n: [] for n in names}
    for _ in range(replicates):
        chosen = [rng.choice(slugs) for _ in slugs]
        picks = [(s, [rng.randrange(sizes[s]) for _ in range(sizes[s])]) for s in chosen]
        for n in names:
            rates = []
            for s, idx in picks:
                entries = cells[n].get(s, [])
                elig = [entries[i][1] for i in idx if entries[i][0]]
                if elig:
                    rates.append(sum(elig) / len(elig))
            draws[n].append(mean(rates) if rates else float("nan"))
    return draws


def interval(values: list[float]) -> list[float] | None:
    xs = sorted(v for v in values if not math.isnan(v))
    if not xs:
        return None
    return [xs[min(len(xs) - 1, int(0.025 * len(xs)))], xs[min(len(xs) - 1, int(0.975 * len(xs)))]]


def frame_analysis(rows: list[dict[str, Any]], frame: str, replicates: int) -> dict[str, Any]:
    rows = [r for r in rows if r["_frame_root"]["frame"] == frame]
    slugs = sorted({r["_frame_root"]["slug"] for r in rows})
    out: dict[str, Any] = {
        "frozen_roots": len(rows),
        "repositories": len(slugs),
        "rows_present": sum(not r.get("missing") for r in rows),
        "lenient_evaluable": sum(r.get("worker_ok") is True for r in rows),
        "strict_evaluable": sum(r.get("strict_evaluable") is True for r in rows),
        "env_before_fallback_roots": sum(r.get("worker_ok") is True and r.get("env_before_available") is False
                                         for r in rows),
        "audit_matches_lenient_all_roots": sum(r.get("audit_matches_lenient_all") is True for r in rows),
        "theorem_start_roots": sum(r.get("worker_ok") is True and (r.get("position") or {}).get("theoremStart") is True
                                   for r in rows),
    }
    table = []
    flags: dict[tuple, dict[str, list[tuple[bool, int]]]] = {}
    for criterion in CRITERIA:
        for view in VIEWS:
            for rep in REPRESENTATIONS:
                for label in LABELS:
                    pos_by: dict[str, list[int]] = defaultdict(list)
                    nt_by: dict[str, list[int]] = defaultdict(list)
                    pos_cell: dict[str, list[tuple[bool, int]]] = defaultdict(list)
                    nt_cell: dict[str, list[tuple[bool, int]]] = defaultdict(list)
                    for row in rows:
                        slug = row["_frame_root"]["slug"]
                        eligible = root_eligible(row, criterion)
                        p, n = witness(row, criterion, view, rep, label) if eligible else (False, False)
                        pos_cell[slug].append((eligible, int(p)))
                        nt_cell[slug].append((eligible, int(n)))
                        if eligible:
                            pos_by[slug].append(int(p))
                            nt_by[slug].append(int(n))
                    flags[(criterion, view, rep, label, "positive")] = pos_cell
                    flags[(criterion, view, rep, label, "nonterminal")] = nt_cell
                    cell = {
                        "criterion": criterion, "view": view, "representation": rep, "label": label,
                        "roots": sum(len(v) for v in pos_by.values()),
                        "positive": sum(sum(v) for v in pos_by.values()),
                        "nonterminal": sum(sum(v) for v in nt_by.values()),
                        "positive_macro_mean": macro(pos_by),
                        "nonterminal_macro_mean": macro(nt_by),
                        "repository_rates_nonterminal": {s: (sum(v) / len(v) if v else None)
                                                         for s, v in sorted(nt_by.items())},
                    }
                    if frame == "case_series":
                        for metric, by in (("positive", pos_by), ("nonterminal", nt_by)):
                            rates = [sum(v) / len(v) for v in by.values() if v]
                            if len(rates) >= 2:
                                half = T_975_DF3 * stdev(rates) / math.sqrt(len(rates))
                                cell[f"{metric}_t_interval"] = [mean(rates) - half, mean(rates) + half]
                    table.append(cell)
    out["cells"] = table
    # Primary cells with shared bootstrap indices, plus paired lenient-on-strict-roots cells.
    primary: dict[str, dict[str, list[tuple[bool, int]]]] = {}
    paired_counts = []
    for view in ("full", "dedup"):
        for rep in ("text", "struct"):
            for metric in ("positive", "nonterminal"):
                for criterion in ("lenient", "strict"):
                    primary[f"{criterion}|{view}|{rep}|{metric}"] = flags[(criterion, view, rep, "head", metric)]
                lenient_on_strict: dict[str, list[tuple[bool, int]]] = defaultdict(list)
                change = Counter()
                for row in rows:
                    slug = row["_frame_root"]["slug"]
                    ok = row.get("strict_evaluable") is True
                    if ok:
                        lp, ln = witness(row, "lenient", view, rep, "head")
                        sp, sn = witness(row, "strict", view, rep, "head")
                        before, after = (lp, sp) if metric == "positive" else (ln, sn)
                        change[f"{int(before)}->{int(after)}"] += 1
                        lenient_on_strict[slug].append((True, int(before)))
                    else:
                        lenient_on_strict[slug].append((False, 0))
                primary[f"lenient_on_strict_roots|{view}|{rep}|{metric}"] = lenient_on_strict
                paired_counts.append({"view": view, "representation": rep, "metric": metric,
                                      "label": "head", "roots": sum(change.values()),
                                      "positive_to_negative": change["1->0"],
                                      "negative_to_positive": change["0->1"],
                                      "unchanged_positive": change["1->1"],
                                      "unchanged_negative": change["0->0"]})
    draws = two_level_bootstrap(primary, BOOTSTRAP_SEED + (0 if frame == "case_series" else 1), replicates)
    out["primary_bootstrap"] = {}
    for name in sorted(primary):
        cell = primary[name]
        by = {s: [v for e, v in entries if e] for s, entries in cell.items()}
        out["primary_bootstrap"][name] = {"macro_mean": macro(by), "interval_95": interval(draws[name])}
    for item in paired_counts:
        key = f"{item['view']}|{item['representation']}|{item['metric']}"
        diff = [a - b for a, b in zip(draws[f"strict|{key}"], draws[f"lenient_on_strict_roots|{key}"])]
        item["macro_difference_strict_minus_lenient"] = (
            (out["primary_bootstrap"][f"strict|{key}"]["macro_mean"] or 0)
            - (out["primary_bootstrap"][f"lenient_on_strict_roots|{key}"]["macro_mean"] or 0))
        item["difference_interval_95"] = interval(diff)
    out["paired_changes"] = paired_counts
    out.update(branch_summaries(rows))
    out["sensitivity"] = sensitivity(rows)
    return out


def branch_summaries(rows: list[dict[str, Any]]) -> dict[str, Any]:
    reasons: dict[str, Counter] = defaultdict(Counter)
    contamination: dict[str, Counter] = defaultdict(Counter)
    exact = {True: Counter(), False: Counter()}
    shifted = Counter()
    for row in rows:
        if row.get("worker_ok") is not True:
            continue
        start = (row.get("position") or {}).get("theoremStart") is True
        for branch in [row["authored"], *row["branches"]]:
            tactic = "<authored>" if branch["source"] == "authored" else branch["tactic"]
            if branch["lenient"]["executable"]:
                reasons[tactic][branch["strict_failure_reason"] or "strict_success"] += 1
                audit = branch["audit"]
                flags = {"self_reference": audit.get("selfReference") is True,
                         "recursive_self_use": audit.get("recursiveSelfUse") is True,
                         "sorry": audit.get("proofHasSorry") is True,
                         "error_message": int(audit.get("errorMessages") or 0) > 0}
                for key, value in flags.items():
                    contamination[tactic][key] += int(value)
                contamination[tactic]["any"] += int(any(flags.values()))
                contamination[tactic]["lenient_successes"] += 1
                if branch["strict_success"]:
                    for rep in ("text", "struct"):
                        if branch["strict"]["endpoint"][f"key_{rep}"] != branch["lenient"]["endpoint"][f"key_{rep}"]:
                            shifted[rep] += 1
                    shifted["both_succeed"] += 1
            if tactic == "exact?" and row.get("strict_evaluable") is True:
                exact[start]["attempts"] += 1
                exact[start]["lenient_success"] += int(branch["lenient"]["executable"])
                exact[start]["strict_success"] += int(branch["strict_success"])
    return {
        "strict_failure_reasons_by_program": {t: dict(c) for t, c in sorted(reasons.items())},
        "lenient_audit_flags_by_program": {t: dict(c) for t, c in sorted(contamination.items())},
        "exact_question_mark": {"theorem_start": dict(exact[True]), "elsewhere": dict(exact[False])},
        "strict_endpoint_differs_from_lenient": dict(shifted),
    }


def sensitivity(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    ok = [r for r in rows if r.get("strict_evaluable") is True]
    no_fallback = [r for r in ok if r.get("env_before_available") is True]
    for view in ("full", "dedup"):
        for rep in ("text", "struct"):
            key = f"{view}|{rep}"
            out[f"strict_without_env_fallback|{key}"] = {
                "roots": len(no_fallback),
                "nonterminal": sum(witness(r, "strict", view, rep, "head")[1] for r in no_fallback)}
            out[f"strict_without_exact|{key}"] = {
                "roots": len(ok),
                "nonterminal": sum(witness(r, "strict", "full_no_exact" if view == "full" else view, rep, "head")[1]
                                   for r in ok)}
            files: dict[tuple[str, str], list[int]] = defaultdict(list)
            for r in ok:
                files[(r["_frame_root"]["slug"], r["_frame_root"]["file_path"])].append(
                    int(witness(r, "strict", view, rep, "head")[1]))
            out[f"strict_file_equal_weight|{key}"] = mean(sum(v) / len(v) for v in files.values()) if files else None
            by: dict[str, list[int]] = defaultdict(list)
            for r in ok:
                by[r["_frame_root"]["slug"]].append(int(witness(r, "strict", view, rep, "head")[1]))
            out[f"strict_leave_one_repository_out|{key}"] = {
                s: macro({k: v for k, v in by.items() if k != s}) for s in sorted(by)}
    return out


def analyze(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    protocol = read_json(root / "frozen/protocol.json")
    assert_sealed(protocol, "Exp65 protocol")
    if not args.skip_lock_check:
        validate_locks(protocol)
    _, rows = load_rows(root)
    value: dict[str, Any] = {"version": 1, "protocol_version": PROTOCOL_VERSION,
                             "protocol_sha256": file_sha256(root / "frozen/protocol.json"),
                             "bootstrap": {"seed": BOOTSTRAP_SEED, "replicates": args.replicates}}
    for frame in ("case_series", "strict_frame"):
        value[frame] = frame_analysis(rows, frame, args.replicates)
    comparison = root / "comparison/reference_comparison.json"
    value["reproduction_gate"] = read_json(comparison).get("reproduction_gate") if comparison.is_file() else None
    root_table = []
    for row in rows:
        fr = row["_frame_root"]
        entry = {"root_id": fr["root_id"], "frame": fr["frame"], "slug": fr["slug"],
                 "worker_ok": row.get("worker_ok"), "strict_evaluable": row.get("strict_evaluable"),
                 "theorem_start": (row.get("position") or {}).get("theoremStart"),
                 "env_before_available": row.get("env_before_available")}
        if row.get("worker_ok"):
            for criterion in ("lenient", "strict"):
                for view in ("full", "dedup"):
                    for rep in ("text", "struct"):
                        p, n = witness(row, criterion, view, rep, "head")
                        entry[f"{criterion}|{view}|{rep}"] = [int(p), int(n)]
        root_table.append(entry)
    atomic_jsonl_dump(root_table, root / "analysis/root_table.jsonl")
    value["root_table_sha256"] = file_sha256(root / "analysis/root_table.jsonl")
    atomic_json_dump(seal(value), root / "analysis/summary.json")
    for frame in ("case_series", "strict_frame"):
        f = value[frame]
        print(json.dumps({"frame": frame, **{k: f[k] for k in (
            "frozen_roots", "lenient_evaluable", "strict_evaluable", "env_before_fallback_roots")}}))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--replicates", type=int, default=BOOTSTRAP_REPLICATES)
    parser.add_argument("--skip-lock-check", action="store_true",
                        help="development only; the formal analysis checks the code locks")
    return parser.parse_args()


if __name__ == "__main__":
    analyze(parse_args())
