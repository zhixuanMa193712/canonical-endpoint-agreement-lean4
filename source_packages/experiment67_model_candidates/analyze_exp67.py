"""Prespecified analysis of Exp67 (frozen with the protocol).

Reads the sealed chunk rows, the frozen candidates, and the 23-program rows of
the same roots from the exported Exp65 and Exp66 results, and writes
analysis/summary.json. The measures follow ANALYSIS_PLAN in freeze_exp67.py.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, median
from typing import Any

from experiment67_protocol import (
    ARTIFACT_ROOT, BOOTSTRAP_REPLICATES, BOOTSTRAP_SEED, FRAMES, MODEL_ORDER,
    MZX_ROOT, PROTOCOL_VERSION, assert_sealed, atomic_json_dump, atomic_jsonl_dump, file_sha256, group_of,
    read_json, read_jsonl, safe_slug, seal, tactic_head, validate_locks,
)
from run_exp67 import paths, work_items

CRITERIA = ("strict", "lenient")
REPRESENTATIONS = ("text", "struct")
ARMS = ("start", "middle", "all")
PRIMARY_MODEL = MODEL_ORDER[0]


# --- branch views (as in Exp65) ---------------------------------------------------

def branch_view(branch: dict[str, Any], criterion: str) -> tuple[bool, dict[str, Any] | None]:
    if criterion == "strict":
        return branch["strict_success"], branch["strict"].get("endpoint")
    return branch["lenient"]["executable"], branch["lenient"].get("endpoint")


def row_eligible(row: dict[str, Any] | None, criterion: str) -> bool:
    if row is None:
        return False
    return (row.get("strict_evaluable") if criterion == "strict" else row.get("worker_ok")) is True


def classify(a: dict[str, Any], b: dict[str, Any]) -> str:
    if a["head"] == b["head"]:
        return "same_name"
    if group_of(a["head"]) == group_of(b["head"]):
        return "same_group"
    return "cross_group"


def measure(branches: list[dict[str, Any]], initial: dict[str, Any], criterion: str, rep: str,
            b: int) -> dict[str, Any]:
    """Per-root measures over a list of branches (distinct candidates)."""
    members = []
    for order, branch in enumerate(branches):
        ok, end = branch_view(branch, criterion)
        if not ok or end is None or end[f"key_{rep}"] == initial[f"key_{rep}"]:
            continue
        members.append({"order": order, "head": tactic_head(branch["tactic"]), "end": end[f"key_{rep}"],
                        "goals": end["goal_count"]})
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for m in members:
        groups[m["end"]].append(m)
    nonterminal = [m for m in members if m["goals"] > 0]
    k = len(nonterminal)
    u = len({m["end"] for m in nonterminal})
    out: dict[str, Any] = {
        "b": b, "k": k, "u": u, "terminal_successes": len(members) - k,
        "duplicate_share": (k - u) / k if k else None, "saved_calls": b * (k - u),
        "positive": any(len(g) >= 2 for g in groups.values()),
        "nonterminal_positive": any(len(g) >= 2 and g[0]["goals"] > 0 for g in groups.values()),
        "nonterminal_positive_two_names": any(
            g[0]["goals"] > 0 and len({m["head"] for m in g}) >= 2 for g in groups.values()),
        "composition": Counter(), "classes": {"same_name": False, "same_group": False, "cross_group": False},
    }
    for g in groups.values():
        if len(g) < 2 or g[0]["goals"] == 0:
            continue
        for i in range(len(g)):
            for j in range(i + 1, len(g)):
                out["classes"][classify(g[i], g[j])] = True
        for m in g[1:]:
            out["composition"][classify(m, g[0])] += 1
    out["composition"] = dict(out["composition"])
    return out


# --- loading ------------------------------------------------------------------------

def locate(explicit: str | None, name: str) -> Path:
    for path in ([Path(explicit)] if explicit else [MZX_ROOT / "exports" / name, MZX_ROOT / name]):
        if path.is_file():
            return path.resolve()
    raise FileNotFoundError(f"{name} not found; pass its path")


def panel_rows(exp65_zip: Path, exp66_zip: Path, panel_results: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """source_root_id -> 23-program row, for Exp65 and Exp66 roots, from the archives frozen in the protocol."""
    out: dict[str, dict[str, Any]] = {}
    for archive_path, source in ((exp65_zip, "exp65"), (exp66_zip, "exp66")):
        spec = panel_results[source]
        if file_sha256(archive_path) != spec["sha256"]:
            raise ValueError(f"{source} results archive is not the one frozen in the protocol")
        prefix = spec["prefix"]
        with zipfile.ZipFile(archive_path) as archive:
            if hashlib.sha256(archive.read(prefix + "frozen/protocol.json")).hexdigest() != spec["protocol_sha256"]:
                raise ValueError(f"{source} results archive protocol changed")
            names = set(archive.namelist())
            for r in json.loads(archive.read(prefix + "frame/roots.json").decode("utf-8")):
                name = prefix + f"execution/rows/{r['frame']}/{safe_slug(r['slug'])}/{r['rid']}.json"
                if name in names:
                    row = json.loads(archive.read(name).decode("utf-8"))
                    assert_sealed(row, f"{source} row {r['root_id']}")
                    out[f"{source}:{r['root_id']}"] = row
    return out


def assemble(root: Path, entries: list[dict[str, Any]], candidate_rows: list[dict[str, Any]],
             panel: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    items = work_items(entries, candidate_rows)
    rows: dict[tuple[str, str], dict[int, dict[str, Any]]] = defaultdict(dict)
    for item in items:
        p = paths(root / "execution", item)["rows"]
        if p.is_file():
            row = read_json(p)
            assert_sealed(row, f"row {item['item_id']}")
            if row["candidate_order"] != item["candidates"] or row["root_id"] != item["entry"]["root_id"]:
                raise ValueError(f"row identity changed: {item['item_id']}")
            rows[(item["entry"]["root_id"], item["model"])][item["chunk_index"]] = row
    by_root = {e["root_id"]: e for e in entries}
    out = []
    for crow in candidate_rows:
        entry = by_root[crow["root_id"]]
        chunk_rows = [rows[(crow["root_id"], crow["model"])].get(k) for k in range(crow["chunks"])]
        base = panel.get(f"{entry['source']}:{entry['source_root_id']}")
        branches = [b for r in chunk_rows if r for b in r["branches"]]
        initials = {json.dumps(r["initial_endpoint"], sort_keys=True) for r in chunk_rows if r}
        record = {"entry": entry, "model": crow["model"], "candidates": crow["candidates"], "panel": base,
                  "chunk_rows": chunk_rows, "branches": branches,
                  "initial": chunk_rows[0]["initial_endpoint"] if chunk_rows and chunk_rows[0] else
                  (base or {}).get("initial_endpoint"),
                  "consistent_initial": len(initials) <= 1}
        for criterion in CRITERIA:
            if crow["chunks"] == 0:
                record[f"eligible_{criterion}"] = row_eligible(base, criterion)
            else:
                record[f"eligible_{criterion}"] = (record["consistent_initial"]
                                                   and all(row_eligible(r, criterion) for r in chunk_rows))
        out.append(record)
    return out


# --- summaries ------------------------------------------------------------------------

def in_arm(record: dict[str, Any], arm: str) -> bool:
    return arm == "all" or record["entry"]["arm"] == arm


def repo_mean(pairs: list[tuple[str, float]]) -> float | None:
    by: dict[str, list[float]] = defaultdict(list)
    for slug, value in pairs:
        by[slug].append(value)
    return mean(mean(v) for v in by.values()) if by else None


def per_root(record: dict[str, Any], criterion: str, rep: str, top16: bool = False) -> dict[str, Any] | None:
    if not record[f"eligible_{criterion}"] or record["initial"] is None:
        return None
    flags = {c["text"]: c["top16"] for c in record["candidates"]}
    branches = [b for b in record["branches"] if not top16 or flags.get(b["tactic"])]
    b = sum(1 for c in record["candidates"] if not top16 or c["top16"])
    return measure(branches, record["initial"], criterion, rep, b)


def panel_measure(record: dict[str, Any], criterion: str, rep: str) -> dict[str, Any] | None:
    base = record["panel"]
    if not row_eligible(base, criterion):
        return None
    return measure(base["branches"], base["initial_endpoint"], criterion, rep, len(base["branches"]))


def summarize(records: list[dict[str, Any]], model: str, frame: str, arm: str, criterion: str, rep: str,
              top16: bool = False) -> dict[str, Any]:
    rows = [(r, per_root(r, criterion, rep, top16)) for r in records
            if r["model"] == model and r["entry"]["frame"] == frame and in_arm(r, arm)]
    rows = [(r, m) for r, m in rows if m is not None]
    slug = lambda r: r["entry"]["slug"]  # noqa: E731
    with_k = [(r, m) for r, m in rows if m["k"] >= 1]
    composition = Counter()
    for _, m in rows:
        composition.update(m["composition"])
    total = sum(composition.values())
    out = {
        "roots": len(rows), "roots_without_candidates": sum(m["b"] == 0 for _, m in rows),
        "roots_with_k": len(with_k),
        "mean_b": mean(m["b"] for _, m in rows) if rows else None,
        "mean_k": mean(m["k"] for _, m in rows) if rows else None,
        "mean_u": mean(m["u"] for _, m in rows) if rows else None,
        "duplicate_share_median": median(m["duplicate_share"] for _, m in with_k) if with_k else None,
        "duplicate_share_repository_mean": repo_mean([(slug(r), m["duplicate_share"]) for r, m in with_k]),
        "positive_repository_mean": repo_mean([(slug(r), float(m["positive"])) for r, m in rows]),
        "nonterminal_positive_repository_mean": repo_mean([(slug(r), float(m["nonterminal_positive"])) for r, m in rows]),
        "nonterminal_positive_pooled": (sum(m["nonterminal_positive"] for _, m in rows) / len(rows)) if rows else None,
        "class_repository_mean": {c: repo_mean([(slug(r), float(m["classes"][c])) for r, m in rows])
                                  for c in ("same_name", "same_group", "cross_group")},
        "duplicate_composition": {c: composition[c] for c in ("same_name", "same_group", "cross_group")},
        "duplicate_composition_share": {c: (composition[c] / total if total else None)
                                        for c in ("same_name", "same_group", "cross_group")},
        "saved_calls_mean": mean(m["saved_calls"] for _, m in rows) if rows else None,
        "saved_calls_median": median(m["saved_calls"] for _, m in rows) if rows else None,
    }
    return out


def paired(records: list[dict[str, Any]], frame: str, arm: str, criterion: str, rep: str,
           kind: str) -> dict[str, list[tuple[str, float]]]:
    """slug -> per-root paired differences, for 'panel' (primary model minus the 23 programs) or 'models'."""
    by_root: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for r in records:
        if r["entry"]["frame"] == frame and in_arm(r, arm):
            by_root[r["entry"]["root_id"]][r["model"]] = r
    out: dict[str, list[tuple[str, float]]] = {"nonterminal": [], "duplicate_share": []}
    for root_id, models in by_root.items():
        first = models.get(PRIMARY_MODEL)
        if first is None:
            continue
        a = per_root(first, criterion, rep)
        if kind == "panel":
            b = panel_measure(first, criterion, rep)
            a_nt = a["nonterminal_positive_two_names"] if a else None
            b_nt = b["nonterminal_positive_two_names"] if b else None
        else:
            other = models.get(MODEL_ORDER[1])
            b = per_root(other, criterion, rep) if other else None
            a_nt = a["nonterminal_positive"] if a else None
            b_nt = b["nonterminal_positive"] if b else None
        if a is None or b is None:
            continue
        slug = first["entry"]["slug"]
        out["nonterminal"].append((slug, float(a_nt) - float(b_nt)))
        if a["duplicate_share"] is not None and b["duplicate_share"] is not None:
            out["duplicate_share"].append((slug, a["duplicate_share"] - b["duplicate_share"]))
    return out


def bootstrap(cells: dict[str, dict[str, list[tuple[bool, float]]]], seed: int, replicates: int) -> dict[str, list[float]]:
    """cells[name][slug] = (eligible, value) over the same root list per slug; shared indices."""
    names = sorted(cells)
    slugs = sorted({s for c in cells.values() for s in c})
    sizes = {s: max(len(cells[n].get(s, [])) for n in names) for s in slugs}
    rng = random.Random(seed)
    draws: dict[str, list[float]] = {n: [] for n in names}
    for _ in range(replicates):
        picks = [(s, [rng.randrange(sizes[s]) for _ in range(sizes[s])]) for s in (rng.choice(slugs) for _ in slugs)]
        for n in names:
            means = []
            for s, idx in picks:
                entries = cells[n].get(s, [])
                values = [entries[i][1] for i in idx if i < len(entries) and entries[i][0]]
                if values:
                    means.append(sum(values) / len(values))
            draws[n].append(mean(means) if means else float("nan"))
    return draws


def interval(values: list[float]) -> list[float] | None:
    xs = sorted(v for v in values if not math.isnan(v))
    if not xs:
        return None
    return [xs[min(len(xs) - 1, int(0.025 * len(xs)))], xs[min(len(xs) - 1, int(0.975 * len(xs)))]]


def bootstrap_cells(records: list[dict[str, Any]], frame: str) -> dict[str, dict[str, list[tuple[bool, float]]]]:
    """Strict-rule cells with intervals, each over the frame's full root list per repository."""
    roots = sorted({(r["entry"]["slug"], r["entry"]["root_id"]) for r in records if r["entry"]["frame"] == frame})
    order: dict[str, list[str]] = defaultdict(list)
    for slug, root_id in roots:
        order[slug].append(root_id)
    index = {(r["entry"]["root_id"], r["model"]): r for r in records}
    cells: dict[str, dict[str, list[tuple[bool, float]]]] = {}
    for arm in ("start", "middle"):
        for rep in REPRESENTATIONS:
            for model in MODEL_ORDER:
                nt, dup = defaultdict(list), defaultdict(list)
                for slug, ids in order.items():
                    for root_id in ids:
                        r = index.get((root_id, model))
                        m = per_root(r, "strict", rep) if r is not None and in_arm(r, arm) else None
                        nt[slug].append((m is not None, float(m["nonterminal_positive"]) if m else 0.0))
                        ok = m is not None and m["duplicate_share"] is not None
                        dup[slug].append((ok, m["duplicate_share"] if ok else 0.0))
                cells[f"{model}|{arm}|{rep}|nonterminal_positive"] = dict(nt)
                cells[f"{model}|{arm}|{rep}|duplicate_share"] = dict(dup)
            for kind in ("panel", "models"):
                diff_nt, diff_dup = defaultdict(list), defaultdict(list)
                for slug, ids in order.items():
                    for root_id in ids:
                        r = index.get((root_id, PRIMARY_MODEL))
                        value_nt = value_dup = None
                        if r is not None and in_arm(r, arm):
                            a = per_root(r, "strict", rep)
                            if kind == "panel":
                                b = panel_measure(r, "strict", rep)
                                if a and b:
                                    value_nt = float(a["nonterminal_positive_two_names"]) - float(b["nonterminal_positive_two_names"])
                            else:
                                o = index.get((root_id, MODEL_ORDER[1]))
                                b = per_root(o, "strict", rep) if o else None
                                if a and b:
                                    value_nt = float(a["nonterminal_positive"]) - float(b["nonterminal_positive"])
                            if a and b and a["duplicate_share"] is not None and b["duplicate_share"] is not None:
                                value_dup = a["duplicate_share"] - b["duplicate_share"]
                        diff_nt[slug].append((value_nt is not None, value_nt or 0.0))
                        diff_dup[slug].append((value_dup is not None, value_dup or 0.0))
                cells[f"{kind}_difference|{arm}|{rep}|nonterminal_positive"] = dict(diff_nt)
                cells[f"{kind}_difference|{arm}|{rep}|duplicate_share"] = dict(diff_dup)
    return cells


def analyze(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    protocol = read_json(root / "frozen/protocol.json")
    assert_sealed(protocol, "Exp67 protocol")
    if not args.skip_lock_check:
        validate_locks(protocol)
    panel_results = protocol["panel_results"]
    exp65_zip = locate(args.exp65_results, panel_results["exp65"]["name"])
    exp66_zip = locate(args.exp66_results, panel_results["exp66"]["name"])
    panel = panel_rows(exp65_zip, exp66_zip, panel_results)
    entries = read_jsonl(root / "inputs/formal.jsonl")
    records = assemble(root, entries, read_jsonl(root / "candidates/formal.jsonl"), panel)
    value: dict[str, Any] = {"version": 1, "protocol_version": PROTOCOL_VERSION,
                             "protocol_sha256": file_sha256(root / "frozen/protocol.json"),
                             "exp65_results_sha256": file_sha256(exp65_zip),
                             "exp66_results_sha256": file_sha256(exp66_zip),
                             "bootstrap": {"seed": BOOTSTRAP_SEED, "replicates": args.replicates}}
    for frame in FRAMES:
        f: dict[str, Any] = {"roots": sum(e["frame"] == frame for e in entries),
                             "roots_by_arm": dict(Counter(e["arm"] for e in entries if e["frame"] == frame)),
                             "eligible": {f"{m}|{c}": sum(r[f"eligible_{c}"] for r in records
                                                          if r["model"] == m and r["entry"]["frame"] == frame)
                                          for m in MODEL_ORDER for c in CRITERIA}}
        f["summaries"] = [{"model": m, "arm": a, "criterion": c, "representation": rep,
                           **summarize(records, m, frame, a, c, rep)}
                          for m in MODEL_ORDER for a in ARMS for c in CRITERIA for rep in REPRESENTATIONS]
        f["panel_summaries"] = []
        for a in ARMS:
            for c in CRITERIA:
                for rep in REPRESENTATIONS:
                    ms = [(r["entry"]["slug"], panel_measure(r, c, rep)) for r in records
                          if r["model"] == PRIMARY_MODEL and r["entry"]["frame"] == frame and in_arm(r, a)]
                    ms = [(s, m) for s, m in ms if m is not None]
                    f["panel_summaries"].append({
                        "arm": a, "criterion": c, "representation": rep, "roots": len(ms),
                        "duplicate_share_repository_mean": repo_mean(
                            [(s, m["duplicate_share"]) for s, m in ms if m["duplicate_share"] is not None]),
                        "nonterminal_positive_two_names_repository_mean": repo_mean(
                            [(s, float(m["nonterminal_positive_two_names"])) for s, m in ms])})
        f["paired"] = []
        for kind in ("panel", "models"):
            for a in ARMS:
                for c in CRITERIA:
                    for rep in REPRESENTATIONS:
                        d = paired(records, frame, a, c, rep, kind)
                        f["paired"].append({"kind": kind, "arm": a, "criterion": c, "representation": rep,
                                            **{f"{k}_roots": len(v) for k, v in d.items()},
                                            **{f"{k}_repository_mean": repo_mean(v) for k, v in d.items()}})
        f["sensitivity_top16"] = [{"model": m, "arm": a, "representation": rep,
                                   **summarize(records, m, frame, a, "strict", rep, top16=True)}
                                  for m in MODEL_ORDER for a in ARMS for rep in REPRESENTATIONS]
        cells = bootstrap_cells(records, frame)
        draws = bootstrap(cells, BOOTSTRAP_SEED + FRAMES.index(frame), args.replicates)
        f["intervals"] = {name: {"estimate": repo_mean([(s, v) for s, items in cells[name].items()
                                                        for e, v in items if e]),
                                 "interval_95": interval(draws[name])} for name in sorted(cells)}
        value[frame] = f
    table = []
    for r in records:
        entry = {"root_id": r["entry"]["root_id"], "model": r["model"], "frame": r["entry"]["frame"],
                 "slug": r["entry"]["slug"], "arm": r["entry"]["arm"], "b": len(r["candidates"]),
                 "eligible_strict": r["eligible_strict"], "eligible_lenient": r["eligible_lenient"]}
        for rep in REPRESENTATIONS:
            m = per_root(r, "strict", rep)
            if m:
                entry[f"strict|{rep}"] = {k: m[k] for k in ("k", "u", "duplicate_share", "nonterminal_positive",
                                                            "positive", "saved_calls")}
        table.append(entry)
    atomic_jsonl_dump(table, root / "analysis/root_table.jsonl")
    value["root_table_sha256"] = file_sha256(root / "analysis/root_table.jsonl")
    atomic_json_dump(seal(value), root / "analysis/summary.json")
    for frame in FRAMES:
        print(json.dumps({"frame": frame, "roots": value[frame]["roots"], "eligible": value[frame]["eligible"]}))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--exp65-results")
    parser.add_argument("--exp66-results")
    parser.add_argument("--replicates", type=int, default=BOOTSTRAP_REPLICATES)
    parser.add_argument("--skip-lock-check", action="store_true",
                        help="development only; the formal analysis checks the code locks")
    return parser.parse_args()


if __name__ == "__main__":
    analyze(parse_args())
