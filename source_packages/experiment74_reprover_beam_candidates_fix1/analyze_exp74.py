"""Prespecified analysis of Exp74 (frozen with the protocol).

Reads the sealed chunk rows and the frozen candidates of Exp74, and the
ReProver rows and candidates of Exp67 at the same roots (from the Exp67 results
archive), and writes analysis/summary.json. For every beam width, the
candidates of that width are the distinct outputs of its own beam search; the
measures of Exp67 are computed over them, under both success rules and for the
textual, the structural and the combined representation. The measures follow
ANALYSIS_PLAN in freeze_exp74.py.

Correction fix1 (see experiment74_fix1.py). A row written after a failed Lean
process or a target not found has no initial_endpoint; it is read only where it
exists. Such rows are ineligible under both rules, as before. The analysis runs
on the fix1 root and also reports the outcomes of the rows.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, median
from typing import Any

from experiment74_protocol import (
    BOOTSTRAP_REPLICATES, BOOTSTRAP_SEED, EXP67_RESULTS, FRAMES, MZX_ROOT, PRIMARY_WIDTH,
    PROTOCOL_VERSION, WIDTHS, assert_sealed, atomic_json_dump, atomic_jsonl_dump, chunks, file_sha256, group_of,
    read_json, read_jsonl, seal, tactic_head, width_candidates,
)
from run_exp74 import paths, work_items
from experiment74_fix1 import FIX1_ROOT, check_fix1_root

CRITERIA = ("strict", "lenient")
REPRESENTATIONS = ("text", "struct", "both")
ARMS = ("start", "middle", "all")
SAMPLES = "exp67_samples"


def branch_view(branch: dict[str, Any], criterion: str) -> tuple[bool, dict[str, Any] | None]:
    if criterion == "strict":
        return branch["strict_success"], branch["strict"].get("endpoint")
    return branch["lenient"]["executable"], branch["lenient"].get("endpoint")


def end_key(end: dict[str, Any], rep: str) -> str:
    if rep == "both":
        return json.dumps([end["key_text"], end["key_struct"]])
    return end[f"key_{rep}"]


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
    """Per-root measures over a list of branches (distinct candidates, in candidate order), as in Exp67."""
    members = []
    for order, branch in enumerate(branches):
        ok, end = branch_view(branch, criterion)
        if not ok or end is None or end_key(end, rep) == end_key(initial, rep):
            continue
        members.append({"order": order, "head": tactic_head(branch["tactic"]), "end": end_key(end, rep),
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
        "nonterminal_positive": any(len(g) >= 2 and g[0]["goals"] > 0 for g in groups.values()),
        "nonterminal_positive_two_names": any(
            g[0]["goals"] > 0 and len({m["head"] for m in g}) >= 2 for g in groups.values()),
        "composition": Counter(),
    }
    for g in groups.values():
        if len(g) < 2 or g[0]["goals"] == 0:
            continue
        for m in g[1:]:
            out["composition"][classify(m, g[0])] += 1
    out["composition"] = dict(out["composition"])
    return out


def locate(explicit: str | None, name: str) -> Path:
    for path in ([Path(explicit)] if explicit else [MZX_ROOT / "exports" / name, MZX_ROOT / name]):
        if path.is_file():
            return path.resolve()
    raise FileNotFoundError(f"{name} not found; pass its path")


def exp67_records(archive_path: Path, entries: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """root_id -> {candidates, chunk rows} of Exp67's ReProver samples at the same roots."""
    if file_sha256(archive_path) != EXP67_RESULTS["sha256"]:
        raise ValueError("Exp67 results archive hash mismatch")
    prefix, model = EXP67_RESULTS["prefix"], EXP67_RESULTS["model"]
    out: dict[str, dict[str, Any]] = {}
    with zipfile.ZipFile(archive_path) as z:
        names = set(z.namelist())
        rows = [json.loads(line) for line in z.read(prefix + "candidates/formal.jsonl").decode("utf-8").splitlines()
                if line.strip()]
        by_root = {r["root_id"]: r for r in rows if r["model"] == model}
        for entry in entries:
            crow = by_root.get(entry["root_id"])
            if crow is None:
                continue
            chunk_rows = []
            for k in range(crow["chunks"]):
                name = prefix + f"execution/rows/{model}/{entry['file']}.c{k}.json"
                row = json.loads(z.read(name).decode("utf-8")) if name in names else None
                if row is not None:
                    assert_sealed(row, f"Exp67 row {name}")
                    texts = [c["text"] for c in crow["candidates"]]
                    if row["candidate_order"] != chunks(texts)[k] or row["root_id"] != entry["root_id"]:
                        raise ValueError(f"Exp67 row identity changed: {name}")
                chunk_rows.append(row)
            out[entry["root_id"]] = {"candidates": crow["candidates"], "chunk_rows": chunk_rows}
    return out


def assemble(root: Path, entries: list[dict[str, Any]], candidate_rows: list[dict[str, Any]],
             samples: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    items = work_items(entries, candidate_rows)
    rows: dict[str, dict[int, dict[str, Any]]] = defaultdict(dict)
    for item in items:
        p = paths(root / "execution", item)["rows"]
        if p.is_file():
            row = read_json(p)
            assert_sealed(row, f"row {item['item_id']}")
            if row["candidate_order"] != item["candidates"] or row["root_id"] != item["entry"]["root_id"]:
                raise ValueError(f"row identity changed: {item['item_id']}")
            rows[item["entry"]["root_id"]][item["chunk_index"]] = row
    by_root = {e["root_id"]: e for e in entries}
    out = []
    for crow in candidate_rows:
        entry = by_root[crow["root_id"]]
        chunk_rows = [rows[crow["root_id"]].get(k) for k in range(crow["chunks"])]
        branches = {b["tactic"]: b for r in chunk_rows if r for b in r["branches"]}
        initials = {json.dumps(r.get("initial_endpoint"), sort_keys=True) for r in chunk_rows
                    if r and r.get("initial_endpoint") is not None}
        record = {"entry": entry, "candidates": crow["candidates"], "chunk_rows": chunk_rows, "branches": branches,
                  "initial": chunk_rows[0].get("initial_endpoint") if chunk_rows and chunk_rows[0] else None,
                  "consistent_initial": len(initials) <= 1}
        for criterion in CRITERIA:
            record[f"eligible_{criterion}"] = (bool(chunk_rows) and record["consistent_initial"]
                                               and all(row_eligible(r, criterion) for r in chunk_rows))
        sample = samples.get(crow["root_id"])
        if sample is not None:
            s_rows = sample["chunk_rows"]
            s_initials = {json.dumps(r.get("initial_endpoint"), sort_keys=True) for r in s_rows
                          if r and r.get("initial_endpoint") is not None}
            record["samples"] = {
                "candidates": sample["candidates"],
                "branches": [b for r in s_rows if r for b in r["branches"]],
                "initial": s_rows[0].get("initial_endpoint") if s_rows and s_rows[0] else None,
                **{f"eligible_{c}": bool(s_rows) and len(s_initials) <= 1 and all(row_eligible(r, c) for r in s_rows)
                   for c in CRITERIA}}
        out.append(record)
    return out


def per_root(record: dict[str, Any], source: Any, criterion: str, rep: str) -> dict[str, Any] | None:
    """The measures at one root for one beam width, or for Exp67's samples."""
    if source == SAMPLES:
        sample = record.get("samples")
        if not sample or not sample[f"eligible_{criterion}"] or sample["initial"] is None:
            return None
        return measure(sample["branches"], sample["initial"], criterion, rep, len(sample["candidates"]))
    if not record[f"eligible_{criterion}"] or record["initial"] is None:
        return None
    mine = width_candidates(record["candidates"], int(source))
    branches = [record["branches"][c["text"]] for c in mine if c["text"] in record["branches"]]
    if len(branches) != len(mine):
        return None
    return measure(branches, record["initial"], criterion, rep, len(mine))


def in_arm(record: dict[str, Any], arm: str) -> bool:
    return arm == "all" or record["entry"]["arm"] == arm


def repo_mean(pairs: list[tuple[str, float]]) -> float | None:
    by: dict[str, list[float]] = defaultdict(list)
    for slug, value in pairs:
        by[slug].append(value)
    return mean(mean(v) for v in by.values()) if by else None


def summarize(records: list[dict[str, Any]], source: Any, frame: str, arm: str, criterion: str,
              rep: str) -> dict[str, Any]:
    rows = [(r, per_root(r, source, criterion, rep)) for r in records
            if r["entry"]["frame"] == frame and in_arm(r, arm)]
    rows = [(r, m) for r, m in rows if m is not None]
    slug = lambda r: r["entry"]["slug"]  # noqa: E731
    with_k = [(r, m) for r, m in rows if m["k"] >= 1]
    composition: Counter[str] = Counter()
    for _, m in rows:
        composition.update(m["composition"])
    total = sum(composition.values())
    return {
        "roots": len(rows), "roots_with_k": len(with_k),
        "mean_b": mean(m["b"] for _, m in rows) if rows else None,
        "mean_k": mean(m["k"] for _, m in rows) if rows else None,
        "mean_u": mean(m["u"] for _, m in rows) if rows else None,
        "duplicate_share_median": median(m["duplicate_share"] for _, m in with_k) if with_k else None,
        "duplicate_share_repository_mean": repo_mean([(slug(r), m["duplicate_share"]) for r, m in with_k]),
        "nonterminal_positive_repository_mean": repo_mean([(slug(r), float(m["nonterminal_positive"])) for r, m in rows]),
        "nonterminal_positive_pooled": (sum(m["nonterminal_positive"] for _, m in rows) / len(rows)) if rows else None,
        "duplicate_composition": {c: composition[c] for c in ("same_name", "same_group", "cross_group")},
        "duplicate_composition_share": {c: (composition[c] / total if total else None)
                                        for c in ("same_name", "same_group", "cross_group")},
        "saved_calls_mean": mean(m["saved_calls"] for _, m in rows) if rows else None,
    }


def bootstrap(cells: dict[str, dict[str, list[tuple[bool, float]]]], seed: int, replicates: int) -> dict[str, list[float]]:
    """cells[name][slug] = (eligible, value) over the same root list per slug; shared indices (as in Exp67)."""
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
    """Strict-rule cells with intervals: width 64, Exp67's samples, and their paired difference."""
    roots = sorted({(r["entry"]["slug"], r["entry"]["root_id"]) for r in records if r["entry"]["frame"] == frame})
    order: dict[str, list[str]] = defaultdict(list)
    for slug, root_id in roots:
        order[slug].append(root_id)
    index = {r["entry"]["root_id"]: r for r in records}
    cells: dict[str, dict[str, list[tuple[bool, float]]]] = {}
    for arm in ARMS:
        for rep in REPRESENTATIONS:
            for source in (PRIMARY_WIDTH, SAMPLES):
                nt, dup = defaultdict(list), defaultdict(list)
                for slug, ids in order.items():
                    for root_id in ids:
                        r = index[root_id]
                        m = per_root(r, source, "strict", rep) if in_arm(r, arm) else None
                        nt[slug].append((m is not None, float(m["nonterminal_positive"]) if m else 0.0))
                        ok = m is not None and m["duplicate_share"] is not None
                        dup[slug].append((ok, m["duplicate_share"] if ok else 0.0))
                cells[f"{source}|{arm}|{rep}|nonterminal_positive"] = dict(nt)
                cells[f"{source}|{arm}|{rep}|duplicate_share"] = dict(dup)
            diff = defaultdict(list)
            for slug, ids in order.items():
                for root_id in ids:
                    r = index[root_id]
                    a = per_root(r, PRIMARY_WIDTH, "strict", rep) if in_arm(r, arm) else None
                    b = per_root(r, SAMPLES, "strict", rep) if in_arm(r, arm) else None
                    ok = a is not None and b is not None
                    diff[slug].append((ok, float(a["nonterminal_positive"]) - float(b["nonterminal_positive"])
                                       if ok else 0.0))
            cells[f"beam{PRIMARY_WIDTH}_minus_samples|{arm}|{rep}|nonterminal_positive"] = dict(diff)
    return cells


def row_outcomes(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Descriptive: the outcome of every chunk row, and the roots each kind of failure touches."""
    rows: Counter[str] = Counter()
    roots: dict[str, set[str]] = defaultdict(set)
    for record in records:
        for row in record["chunk_rows"]:
            if row is None:
                kind = "interrupted"
            elif row.get("strict_evaluable") is True:
                kind = "strict_evaluable"
            elif row.get("worker_ok") is True:
                kind = "worker_ok_not_strict"
            else:
                kind = str(row.get("error_type") or "worker_not_ok")
            rows[kind] += 1
            roots[kind].add(record["entry"]["root_id"])
    return {"rows": dict(sorted(rows.items())),
            "roots": {k: sorted(v) if k != "strict_evaluable" else len(v) for k, v in sorted(roots.items())},
            "roots_without_initial_endpoint": sorted(r["entry"]["root_id"] for r in records
                                                     if any(x is not None and x.get("initial_endpoint") is None
                                                            for x in r["chunk_rows"]))}


def analyze(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    protocol = read_json(root / "frozen/protocol.json")
    assert_sealed(protocol, "Exp74 protocol")
    receipt = None if args.skip_lock_check else check_fix1_root(root)
    entries = read_jsonl(root / "inputs/formal.jsonl")
    archive = locate(args.exp67_results, EXP67_RESULTS["name"])
    samples = exp67_records(archive, entries)
    records = assemble(root, entries, read_jsonl(root / "candidates/formal.jsonl"), samples)
    sources: list[Any] = list(WIDTHS) + [SAMPLES]
    value: dict[str, Any] = {"version": 1, "protocol_version": PROTOCOL_VERSION,
                             "protocol_sha256": file_sha256(root / "frozen/protocol.json"),
                             "exp67_results_sha256": file_sha256(archive), "widths": list(WIDTHS),
                             "bootstrap": {"seed": BOOTSTRAP_SEED, "replicates": args.replicates},
                             "fix1_receipt_sha256": (file_sha256(root / "fix/fix1_receipt.json")
                                                     if receipt is not None else None),
                             "row_outcomes": row_outcomes(records)}
    for frame in FRAMES:
        f: dict[str, Any] = {
            "roots": sum(e["frame"] == frame for e in entries),
            "roots_by_arm": dict(Counter(e["arm"] for e in entries if e["frame"] == frame)),
            "eligible": {c: sum(r[f"eligible_{c}"] for r in records if r["entry"]["frame"] == frame) for c in CRITERIA},
            "eligible_exp67_samples": {c: sum(bool(r.get("samples")) and r["samples"][f"eligible_{c}"]
                                              for r in records if r["entry"]["frame"] == frame) for c in CRITERIA},
        }
        f["summaries"] = [{"source": str(s), "arm": a, "criterion": c, "representation": rep,
                           **summarize(records, s, frame, a, c, rep)}
                          for s in sources for a in ARMS for c in CRITERIA for rep in REPRESENTATIONS]
        f["width_curve"] = {f"{a}|{rep}": [{"width": w, **{k: v for k, v in summarize(
            records, w, frame, a, "strict", rep).items() if k in (
            "roots", "mean_b", "mean_k", "mean_u", "nonterminal_positive_repository_mean",
            "duplicate_share_repository_mean")}} for w in WIDTHS] for a in ARMS for rep in REPRESENTATIONS}
        cells = bootstrap_cells(records, frame)
        draws = bootstrap(cells, BOOTSTRAP_SEED + FRAMES.index(frame), args.replicates)
        f["intervals"] = {name: {"estimate": repo_mean([(s, v) for s, items in cells[name].items() for e, v in items if e]),
                                 "interval_95": interval(draws[name])} for name in sorted(cells)}
        value[frame] = f
    table = []
    for r in records:
        row = {"root_id": r["entry"]["root_id"], "frame": r["entry"]["frame"], "slug": r["entry"]["slug"],
               "arm": r["entry"]["arm"], "candidates": len(r["candidates"]), "eligible_strict": r["eligible_strict"],
               "eligible_lenient": r["eligible_lenient"]}
        for s in sources:
            for rep in REPRESENTATIONS:
                m = per_root(r, s, "strict", rep)
                if m:
                    row[f"{s}|strict|{rep}"] = {k: m[k] for k in ("b", "k", "u", "duplicate_share",
                                                                  "nonterminal_positive", "saved_calls")}
        table.append(row)
    atomic_jsonl_dump(table, root / "analysis/root_table.jsonl")
    value["root_table_sha256"] = file_sha256(root / "analysis/root_table.jsonl")
    atomic_json_dump(seal(value), root / "analysis/summary.json")
    for frame in FRAMES:
        primary = {k: v["estimate"] for k, v in value[frame]["intervals"].items()
                   if k.startswith(f"{PRIMARY_WIDTH}|") and k.endswith("nonterminal_positive")}
        print(json.dumps({"frame": frame, "roots": value[frame]["roots"], "eligible": value[frame]["eligible"],
                          "width64_nonterminal_positive": primary}, indent=1))
    print(json.dumps({"row_outcomes": value["row_outcomes"]["rows"],
                      "roots_without_initial_endpoint": value["row_outcomes"]["roots_without_initial_endpoint"]},
                     indent=1))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(FIX1_ROOT))
    parser.add_argument("--exp67-results")
    parser.add_argument("--replicates", type=int, default=BOOTSTRAP_REPLICATES)
    parser.add_argument("--skip-lock-check", action="store_true",
                        help="development only; the formal analysis checks the fix1 root and the code locks")
    return parser.parse_args()


if __name__ == "__main__":
    analyze(parse_args())
