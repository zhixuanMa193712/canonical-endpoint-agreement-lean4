#!/usr/bin/env python3
"""Post hoc control for the list of 18 tactics (Online Resource 1, Table S8).

Recomputes, for the 32-project sample, the rate of sampled states with any
duplicate pair under the earlier success criterion for

  * the full list of 23 tactics,
  * 18 tactics drawn at random from each state's list (1,000 draws, seed 18),
  * the list without five tactics drawn at random from those that succeeded
    at least once in the sample (1,000 draws, seed 5),
  * the list of 18 tactics (near copies and printing tactics removed).

It reads the execution rows of Exp65 fix1, whose text keys use the corrected
normalization, instead of the stored text records of Exp64.  The pair rule,
the list of 18 tactics, and the labels are those of analyze_exp65.py; the
random draws follow round2_analysis.py of release v1.22.5.  No Lean code runs.

Usage:
  python3 random_lists_posthoc.py --exp65 experiment65_strict_reexecution_fix1_results.zip --out out.json
"""
import argparse
import collections
import hashlib
import json
import random
import sys
import types
import zipfile

BASE = "artifacts/v65/strict_reexecution_fix1/"
CODE = "code/experiment65_strict_reexecution_fix1/"


def load_protocol(z):
    """Import tactic_head and deduplicated_panel from the archived protocol module."""
    src = z.read(CODE + "experiment65_protocol.py").decode("utf-8")
    mod = types.ModuleType("experiment65_protocol")
    mod.__file__ = "experiment65_protocol.py"
    exec(compile(src, "experiment65_protocol.py", "exec"), mod.__dict__)
    return mod.tactic_head, mod.deduplicated_panel


def safe_slug(slug):
    return slug.replace("/", "__")


def load_rows(z, frame):
    roots = json.loads(z.read(BASE + "frame/roots.json"))
    names = set(z.namelist())
    rows = []
    for r in roots:
        if r["frame"] != frame:
            continue
        path = f"{BASE}execution/rows/{r['frame']}/{safe_slug(r['slug'])}/{r['rid']}.json"
        if path not in names:
            raise SystemExit(f"missing row {path}")
        row = json.loads(z.read(path))
        if row["theorem_id"] != r["theorem_id"] or row["candidate_order"] != r["candidates"]:
            raise SystemExit(f"row identity changed: {r['root_id']}")
        row["_slug"] = r["slug"]
        rows.append(row)
    return rows


def make_witness(tactic_head):
    def witness(row, allowed, rep, criterion):
        """True when two differently named tactics in `allowed` reach the same new state."""
        initial = row["initial_endpoint"][f"key_{rep}"]
        groups = collections.defaultdict(list)
        for b in row["branches"]:
            if b["tactic"] not in allowed:
                continue
            if criterion == "lenient":
                ok, end = b["lenient"]["executable"], b["lenient"].get("endpoint")
            else:
                ok, end = b["strict_success"], b["strict"].get("endpoint")
            if not ok or end is None or end[f"key_{rep}"] == initial:
                continue
            groups[end[f"key_{rep}"]].append((tactic_head(b["tactic"]), end["goal_count"]))
        pos = nt = False
        for members in groups.values():
            if len({lab for lab, _ in members}) >= 2:
                pos = True
                if members[0][1] > 0:
                    nt = True
        return pos, nt
    return witness


def macro(rows, rep, panel_fn, reps, seed, witness, criterion, metric):
    rng = random.Random(seed)
    slugs = sorted({r["_slug"] for r in rows})
    vals = []
    for _ in range(reps):
        per = collections.defaultdict(list)
        for r in rows:
            allowed = set(panel_fn(list(r["candidate_order"]), rng))
            pos, nt = witness(r, allowed, rep, criterion)
            per[r["_slug"]].append(pos if metric == "any_pair" else nt)
        vals.append(sum(sum(v) / len(v) for v in per.values()) / len(slugs))
    vals.sort()
    out = {"mean": sum(vals) / len(vals)}
    if reps > 1:
        out["p2.5"] = vals[int(0.025 * len(vals))]
        out["p97.5"] = vals[int(0.975 * len(vals)) - 1]
    return out


def analyse(rows, witness, dedup, criterion, metric):
    if criterion == "lenient":
        rows = [r for r in rows if r.get("worker_ok") is True]
    else:
        rows = [r for r in rows if r.get("strict_evaluable") is True]
    def ok(b):
        return b["lenient"]["executable"] if criterion == "lenient" else b["strict_success"]
    productive = sorted({b["tactic"] for r in rows for b in r["branches"]
                         if b.get("source", "candidate") != "authored" and ok(b)})

    def drop5(order, g):
        pool = [t for t in order if t in productive]
        drop = set(g.sample(pool, 5))
        return [t for t in order if t not in drop]

    res = {"states": len(rows), "projects": len({r["_slug"] for r in rows}),
           "criterion": criterion, "metric": metric, "productive_tactics": productive}
    for rep in ("text", "struct"):
        res[rep] = {
            "full_23": macro(rows, rep, lambda o, g: o, 1, 0, witness, criterion, metric),
            "random_18": macro(rows, rep, lambda o, g: g.sample(o, 18), 1000, 18, witness, criterion, metric),
            "drop5_random_productive": macro(rows, rep, drop5, 1000, 5, witness, criterion, metric),
            "list_18": macro(rows, rep, lambda o, g: dedup(o), 1, 0, witness, criterion, metric),
        }
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exp65", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    h = hashlib.sha256(open(a.exp65, "rb").read()).hexdigest()
    z = zipfile.ZipFile(a.exp65)
    tactic_head, dedup = load_protocol(z)
    witness = make_witness(tactic_head)
    out = {"exp65_zip_sha256": h, "post_hoc": True}
    for frame in sorted({r["frame"] for r in json.loads(z.read(BASE + "frame/roots.json"))}):
        rows = load_rows(z, frame)
        out[frame] = {
            "earlier_criterion_any_pair": analyse(rows, witness, dedup, "lenient", "any_pair"),
            "strict_criterion_goals_remaining": analyse(rows, witness, dedup, "strict", "goals_remaining"),
        }
    json.dump(out, open(a.out, "w"), indent=1)
    for frame in out:
        if frame in ("exp65_zip_sha256", "post_hoc"):
            continue
        for k, v in out[frame].items():
            print(frame, k, "states", v["states"], "projects", v["projects"])
            for rep in ("text", "struct"):
                print("  ", rep, {kk: {m: round(100 * x, 1) for m, x in vv.items()} for kk, vv in v[rep].items()})


if __name__ == "__main__":
    sys.exit(main())
