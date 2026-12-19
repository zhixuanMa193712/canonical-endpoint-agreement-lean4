#!/usr/bin/env python3
"""Post hoc analysis (29 November 2026): duplicate rates under the stricter comparison.

The article compares states by printed text, by internal structure, and by both
(the stricter comparison). The frequency studies Exp65 fix1, Exp66 fix1 and Exp67
fixed only the text and the structure comparison in advance. This script adds the
comparison by both after the fact. It runs no tactic; it reuses the archived keys.

Method
  * The rows come from reduce_rows_posthoc.py, which copies the text key, the structure
    key and the goal count of every state from the result archives (SHA-256 checked below).
  * Each state gets a third key, key_both = json.dumps([key_text, key_struct]), exactly as
    the Exp74 analysis defines its "both" representation. Two states have equal key_both
    if and only if both their text keys and their structure keys are equal.
  * The original analysis functions of Exp65, Exp66 and Exp67 are imported unchanged
    (witness, two_level_bootstrap, arm_entries, joint_bootstrap, measure, bootstrap_cells,
    summarize) and are called with the representation "both". Seeds and replicate counts
    are those of the original analyses.
  * Before any value for "both" is reported, the script recomputes the published text and
    structure values with the same code and seeds and checks that they equal the archived
    summaries. It stops if any of them differs.

Usage
  python3 posthoc_stricter_frequency.py --reduced DIR --archived DIR \
      --code65 DIR --code66 DIR --code67 DIR --out results.json
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean

ARCHIVES = {
    "exp65": ("reduced_exp65_fix1.jsonl.gz", "25daf258722e2a6b73dd91aa33ae3577fca28d79e0636e641073d3863a3addf8"),
    "exp66": ("reduced_exp66_fix1.jsonl.gz", "479ccd00d59613f3a7379a5e9e375e2035313ab0c033d4e154abfcd9401c7f63"),
    "exp67": ("reduced_exp67.jsonl.gz", "fc117474145ff99c2a47f5f603a879cc43691c2a55356f3379d4b16ece563550"),
}
TOL = 1e-12


def add_both(endpoint):
    if endpoint is not None:
        endpoint["key_both"] = json.dumps([endpoint["key_text"], endpoint["key_struct"]])


def prepare(row):
    add_both(row.get("initial_endpoint"))
    for b in row.get("branches", []):
        add_both(b["strict"].get("endpoint"))
        add_both(b["lenient"].get("endpoint"))
    return row


def load_reduced(path: Path, expected_sha: str):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        head = json.loads(f.readline())
        if head["archive_sha256"] != expected_sha:
            raise SystemExit(f"{path.name}: archive hash {head['archive_sha256']} is not the expected one")
        texts, rows = {}, {}
        for line in f:
            d = json.loads(line)
            if "text" in d:
                texts[d["name"]] = d["text"]
            else:
                rows[d["name"]] = prepare(d["row"])
    return head, texts, rows


def close(a, b):
    if a is None or b is None:
        return a is b
    if isinstance(a, list):
        return len(a) == len(b) and all(close(x, y) for x, y in zip(a, b))
    return abs(a - b) <= TOL


class Checker:
    def __init__(self, check_intervals=True):
        self.n = 0
        self.failures = []
        self.check_intervals = check_intervals

    def __call__(self, label, ours, archived):
        if label.endswith("interval") and not self.check_intervals:
            return
        self.n += 1
        if not close(ours, archived):
            self.failures.append((label, ours, archived))


def pct(x):
    return None if x is None else round(100 * x, 1)


# --- Exp65: sampled states ------------------------------------------------------------

def exp65(m65, texts, rows, archived, check, replicates):
    frame_roots = json.loads(texts["frame/roots.json"])
    loaded = []
    for r in frame_roots:
        name = f"execution/rows/{r['frame']}/{m65.safe_slug(r['slug'])}/{r['rid']}.json"
        if name in rows:
            row = rows[name]
            if row["theorem_id"] != r["theorem_id"] or row["candidate_order"] != r["candidates"]:
                raise SystemExit(f"Exp65 row identity changed: {r['root_id']}")
        else:
            row = {"theorem_id": r["theorem_id"], "worker_ok": False, "strict_evaluable": False,
                   "missing": True, "branches": [], "candidate_order": r["candidates"]}
        row["_frame_root"] = r
        loaded.append(row)
    out = {}
    for frame in ("case_series", "strict_frame"):
        fr = [r for r in loaded if r["_frame_root"]["frame"] == frame]
        arch_cells = {(c["criterion"], c["view"], c["representation"], c["label"]): c
                      for c in archived[frame]["cells"]}
        res = {"cells": {}, "intervals": {}}
        cells = {}
        for view in ("full", "dedup", "full_no_exact"):
            for rep in ("text", "struct", "both"):
                for label in ("head", "implementation"):
                    nt_by, nt_cell = defaultdict(list), defaultdict(list)
                    for row in fr:
                        slug = row["_frame_root"]["slug"]
                        eligible = m65.root_eligible(row, "strict")
                        _, n = m65.witness(row, "strict", view, rep, label) if eligible else (False, False)
                        nt_cell[slug].append((eligible, int(n)))
                        if eligible:
                            nt_by[slug].append(int(n))
                    count = sum(sum(v) for v in nt_by.values())
                    roots = sum(len(v) for v in nt_by.values())
                    macro = m65.macro(nt_by)
                    res["cells"][f"{view}|{rep}|{label}"] = {"roots": roots, "nonterminal": count,
                                                             "macro_mean": macro}
                    if rep != "both":
                        a = arch_cells[("strict", view, rep, label)]
                        check(f"exp65 {frame} {view}|{rep}|{label} count", count, a["nonterminal"])
                        check(f"exp65 {frame} {view}|{rep}|{label} roots", roots, a["roots"])
                        check(f"exp65 {frame} {view}|{rep}|{label} macro", macro, a["nonterminal_macro_mean"])
                    if view in ("full", "dedup") and label == "head":
                        cells[f"strict|{view}|{rep}|nonterminal"] = dict(nt_cell)
        seed = m65.BOOTSTRAP_SEED + (0 if frame == "case_series" else 1)
        draws = m65.two_level_bootstrap(cells, seed, replicates)
        for name in sorted(cells):
            iv = m65.interval(draws[name])
            res["intervals"][name] = iv
            if "|both|" not in name:
                check(f"exp65 {frame} {name} interval", iv, archived[frame]["primary_bootstrap"][name]["interval_95"])
        out[frame] = res
    return out, loaded


# --- Exp66: later steps against first steps ---------------------------------------------

def exp66(m66, texts66, rows66, rows65_loaded, archived, check, replicates):
    middle = []
    for r in json.loads(texts66["frame/roots.json"]):
        name = f"execution/rows/{r['frame']}/{m66.safe_slug(r['slug'])}/{r['rid']}.json"
        if name in rows66:
            row = rows66[name]
            if row["theorem_id"] != r["theorem_id"] or row["candidate_order"] != r["candidates"]:
                raise SystemExit(f"Exp66 row identity changed: {r['root_id']}")
        else:
            row = {"theorem_id": r["theorem_id"], "worker_ok": False, "strict_evaluable": False,
                   "missing": True, "branches": [], "candidate_order": r["candidates"]}
        row["_root"] = r
        middle.append(row)
    start = []
    for row in rows65_loaded:
        row = dict(row)
        row["_root"] = row["_frame_root"]
        start.append(row)
    protocol = json.loads(texts66["frozen/protocol.json"])
    if protocol["start_arm_results"]["sha256"] != ARCHIVES["exp65"][1]:
        raise SystemExit("Exp66 start arm is not the Exp65 fix1 archive")
    out = {}
    for frame in m66.FRAMES:
        mid = [r for r in middle if r["_root"]["frame"] == frame]
        st = [r for r in start if r["_root"]["frame"] == frame]
        arch_cells = {(c["arm"], c["criterion"], c["view"], c["representation"], c["label"], c["metric"]): c
                      for c in archived[frame]["cells"]}
        arch_diff = {(d["comparison"], d["criterion"], d["view"], d["representation"], d["label"], d["metric"]): d
                     for d in archived[frame]["differences"]}
        res = {"cells": {}, "differences": {}}
        cells = {}
        for view in ("full", "dedup"):
            for rep in ("text", "struct", "both"):
                for label in ("head", "implementation"):
                    e_mid = m66.arm_entries(mid, "strict", view, rep, label, "nonterminal", lambda r: True)
                    e_st = m66.arm_entries(st, "strict", view, rep, label, "nonterminal", m66.at_start)
                    for arm, e in (("middle", e_mid), ("start", e_st)):
                        c = m66.counts(e)
                        r_ = m66.rates(e)
                        macro = mean(r_.values()) if r_ else None
                        res["cells"][f"{arm}|{view}|{rep}|{label}"] = {**c, "macro_mean": macro}
                        if rep != "both":
                            a = arch_cells[(arm, "strict", view, rep, label, "nonterminal")]
                            check(f"exp66 {frame} {arm}|{view}|{rep}|{label} count", c["count"], a["count"])
                            check(f"exp66 {frame} {arm}|{view}|{rep}|{label} roots", c["roots"], a["roots"])
                            check(f"exp66 {frame} {arm}|{view}|{rep}|{label} macro", macro, a["macro_mean"])
                    if label == "head":
                        cells[f"middle-start|strict|{view}|{rep}|head|nonterminal"] = (e_mid, e_st)
        draws = m66.joint_bootstrap(cells, m66.BOOTSTRAP_SEED + m66.FRAMES.index(frame), replicates)
        for name in sorted(cells):
            point, _ = m66.difference(*cells[name])
            iv = m66.interval(draws[name])
            res["differences"][name] = {"difference": point, "interval_95": iv}
            _, crit, view, rep, label, metric = name.split("|")
            if rep != "both":
                a = arch_diff[("middle-start", crit, view, rep, label, metric)]
                check(f"exp66 {frame} {name} difference", point, a["difference"])
                check(f"exp66 {frame} {name} interval", iv, a["interval_95"])
        out[frame] = res
    return out


# --- Exp67: proposals of the two neural provers -----------------------------------------

def exp67(m67, r67, texts67, rows67, rows65, rows66, texts65, texts66, archived, check, replicates):
    protocol = json.loads(texts67["frozen/protocol.json"])
    for source, sha in (("exp65", ARCHIVES["exp65"][1]), ("exp66", ARCHIVES["exp66"][1])):
        if protocol["panel_results"][source]["sha256"] != sha:
            raise SystemExit(f"Exp67 panel archive for {source} is not the expected one")
    panel = {}
    for source, texts, rows in (("exp65", texts65, rows65), ("exp66", texts66, rows66)):
        for r in json.loads(texts["frame/roots.json"]):
            name = f"execution/rows/{r['frame']}/{m67.safe_slug(r['slug'])}/{r['rid']}.json"
            if name in rows:
                panel[f"{source}:{r['root_id']}"] = rows[name]
    entries = [json.loads(l) for l in texts67["inputs/formal.jsonl"].splitlines() if l.strip()]
    candidate_rows = [json.loads(l) for l in texts67["candidates/formal.jsonl"].splitlines() if l.strip()]
    items = r67.work_items(entries, candidate_rows)
    by_item = defaultdict(dict)
    for item in items:
        name = f"execution/rows/{item['model']}/{item['entry']['file']}.c{item['chunk_index']}.json"
        if name in rows67:
            row = rows67[name]
            if row["candidate_order"] != item["candidates"] or row["root_id"] != item["entry"]["root_id"]:
                raise SystemExit(f"Exp67 row identity changed: {item['item_id']}")
            by_item[(item["entry"]["root_id"], item["model"])][item["chunk_index"]] = row
    by_root = {e["root_id"]: e for e in entries}
    records = []
    for crow in candidate_rows:
        entry = by_root[crow["root_id"]]
        chunk_rows = [by_item[(crow["root_id"], crow["model"])].get(k) for k in range(crow["chunks"])]
        base = panel.get(f"{entry['source']}:{entry['source_root_id']}")
        branches = [b for r in chunk_rows if r for b in r["branches"]]
        initials = {json.dumps(r["initial_endpoint"], sort_keys=True) for r in chunk_rows if r}
        record = {"entry": entry, "model": crow["model"], "candidates": crow["candidates"], "panel": base,
                  "branches": branches,
                  "initial": chunk_rows[0]["initial_endpoint"] if chunk_rows and chunk_rows[0] else
                  (base or {}).get("initial_endpoint"),
                  "consistent_initial": len(initials) <= 1}
        for criterion in m67.CRITERIA:
            if crow["chunks"] == 0:
                record[f"eligible_{criterion}"] = m67.row_eligible(base, criterion)
            else:
                record[f"eligible_{criterion}"] = (record["consistent_initial"]
                                                   and all(m67.row_eligible(r, criterion) for r in chunk_rows))
        records.append(record)
    m67.REPRESENTATIONS = ("text", "struct", "both")
    out = {}
    for frame in m67.FRAMES:
        arch = archived[frame]
        arch_sum = {(s["model"], s["arm"], s["criterion"], s["representation"]): s for s in arch["summaries"]}
        res = {"summaries": {}, "intervals": {}}
        for model in m67.MODEL_ORDER:
            for arm in ("start", "middle"):
                for rep in ("text", "struct", "both"):
                    s = m67.summarize(records, model, frame, arm, "strict", rep)
                    keep = {k: s[k] for k in ("roots", "roots_with_k", "mean_b", "mean_k", "mean_u",
                                              "duplicate_share_repository_mean",
                                              "nonterminal_positive_repository_mean", "saved_calls_mean")}
                    res["summaries"][f"{model}|{arm}|{rep}"] = keep
                    if rep != "both":
                        a = arch_sum[(model, arm, "strict", rep)]
                        for k, v in keep.items():
                            check(f"exp67 {frame} {model}|{arm}|{rep} {k}", v, a[k])
        cells = m67.bootstrap_cells(records, frame)
        draws = m67.bootstrap(cells, m67.BOOTSTRAP_SEED + m67.FRAMES.index(frame), replicates)
        for name in sorted(cells):
            est = m67.repo_mean([(s, v) for s, items in cells[name].items() for e, v in items if e])
            iv = m67.interval(draws[name])
            res["intervals"][name] = {"estimate": est, "interval_95": iv}
            if "|both|" not in name:
                a = arch["intervals"][name]
                check(f"exp67 {frame} {name} estimate", est, a["estimate"])
                check(f"exp67 {frame} {name} interval", iv, a["interval_95"])
        out[frame] = res
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--reduced", required=True)
    p.add_argument("--archived", required=True)
    p.add_argument("--code65", required=True)
    p.add_argument("--code66", required=True)
    p.add_argument("--code67", required=True)
    p.add_argument("--replicates", type=int, default=10_000)
    p.add_argument("--out", required=True)
    args = p.parse_args()
    for d in (args.code65, args.code66, args.code67):
        sys.path.insert(0, str(Path(d).resolve()))
    import analyze_exp65 as m65
    import analyze_exp66 as m66
    import analyze_exp67 as m67
    import run_exp67 as r67

    red, arc = Path(args.reduced), Path(args.archived)
    _, t65, rows65 = load_reduced(red / ARCHIVES["exp65"][0], ARCHIVES["exp65"][1])
    _, t66, rows66 = load_reduced(red / ARCHIVES["exp66"][0], ARCHIVES["exp66"][1])
    _, t67, rows67 = load_reduced(red / ARCHIVES["exp67"][0], ARCHIVES["exp67"][1])
    a65 = json.loads((arc / "archived_summary_exp65_fix1.json").read_text())
    a66 = json.loads((arc / "archived_summary_exp66_fix1.json").read_text())
    a67 = json.loads((arc / "archived_summary_exp67.json").read_text())

    check = Checker(check_intervals=(args.replicates == 10_000))
    res65, loaded65 = exp65(m65, t65, rows65, a65, check, args.replicates)
    res66 = exp66(m66, t66, rows66, loaded65, a66, check, args.replicates)
    res67 = exp67(m67, r67, t67, rows67, rows65, rows66, t65, t66, a67, check, args.replicates)
    if check.failures:
        for f in check.failures[:40]:
            print("MISMATCH", f)
        raise SystemExit(f"{len(check.failures)} of {check.n} published values were not reproduced")
    value = {"post_hoc": True, "date": "2026-11-29",
             "reproduced_published_values": check.n,
             "archives_sha256": {k: v[1] for k, v in ARCHIVES.items()},
             "archived_summaries_sha256": {
                 f: hashlib.sha256((arc / f).read_bytes()).hexdigest()
                 for f in ("archived_summary_exp65_fix1.json", "archived_summary_exp66_fix1.json",
                           "archived_summary_exp67.json")},
             "replicates": args.replicates,
             "exp65": res65, "exp66": res66, "exp67": res67}
    Path(args.out).write_text(json.dumps(value, indent=1, sort_keys=True) + "\n")
    print(json.dumps({"reproduced_published_values": check.n, "out": args.out}))


if __name__ == "__main__":
    main()
