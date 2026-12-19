"""Post hoc re-analysis of the Exp69 fix1 pairs with clustering by project and state.

Reads experiment69_key_continuation_fix1_results.zip directly (no extraction) and runs no Lean code.
For every kind of pair and comparison of Table 6 it reports
  * the pairs compared, with the number of states and projects behind them;
  * the failing pairs, with the number of states and projects behind them;
  * the pooled share of failing pairs, with a 95% interval from a two-level bootstrap that resamples
    projects and then states within projects (10,000 replicates, seed 690171);
  * the share with projects weighted equally and states weighted equally within projects;
and the same for the pairs that remain after the post hoc exclusion of idle steps and differences in
numbering (the classification of exp69_posthoc_classification.py, recomputed here from the zip).
The sampled pairs equal under both comparisons are also weighted by the 12,137 pairs they represent.
"""
import json, math, random, re, sys, types, zipfile
from collections import defaultdict, Counter

ZIP, OUT = sys.argv[1], sys.argv[2]
R = "artifacts/v69/key_continuation_fix1/"
z = zipfile.ZipFile(ZIP)
proto = types.ModuleType("p69"); proto.__dict__["__file__"] = "/tmp/p69/experiment69_protocol.py"
exec(compile(z.read("code/experiment69_key_continuation_fix1/experiment69_protocol.py").decode(), "p69", "exec"), proto.__dict__)
normalize_text = proto.normalize_text
NUMBERING = re.compile(r"_proof_\d+|_auxLemma\.\d+|_fvar\.\d+|\?u\.\d+|\?m\.\d+|_uniq\.\d+")
BENIGN = {"success_differs_stutter", "result_differs_numbering_only"}
SEED, REPS, POP_BOTH = 690171, 10000, 12137

def jl(name):
    with z.open(name) as f:
        for line in f:
            if line.strip():
                yield json.loads(line)

viol = list(jl(R + "analysis/formal/violations.jsonl"))
need = defaultdict(set)
for v in viol:
    need[v["a"]].add(v["tactic"]); need[v["b"]].add(v["tactic"])
branch, steps = {}, {}
for job in jl(R + "frozen/formal/jobs.jsonl"):
    name = R + "execution/formal/rows/" + job["job_id"] + ".json"
    try:
        row = json.loads(z.read(name))
    except KeyError:
        continue
    for rec in row.get("branches") or []:
        m = rec["member_id"]
        if m not in need:
            continue
        branch[m] = rec["branch"].get("endpoint") or {}
        for s in rec["continuations"]:
            if s["tactic"] in need[m]:
                steps[(m, s["tactic"])] = {"ok": s["ok"], "endpoint": s.get("endpoint") or {}}

def raw(m, t):
    sha = steps[(m, t)]["endpoint"].get("raw_state_sha256")
    return z.read(R + "content_store/state_raw/%s/%s.txt" % (sha[:2], sha)).decode("utf-8") if sha else None

def kind_of(v):
    k, t, a, b = v["key"], v["tactic"], v["a"], v["b"]
    if v["kind"] == "success_differs":
        ok = a if steps[(a, t)]["ok"] else b
        same = steps[(ok, t)]["endpoint"].get("key_" + k) == branch[ok].get("key_" + k)
        return "success_differs_stutter" if same else "success_differs_progress"
    na, nb = normalize_text(raw(a, t)), normalize_text(raw(b, t))
    if na != nb and NUMBERING.sub("#", na) == NUMBERING.sub("#", nb):
        return "result_differs_numbering_only"
    return "result_differs_other"

kinds = defaultdict(set)          # (key, pair_id) -> kinds of its failures
instances = Counter()
for v in viol:
    kd = kind_of(v)
    kinds[(v["key"], v["pair_id"])].add(kd)
    instances[(v["key"], v["class"], kd)] += 1

cells = [("text", "text_only"), ("text", "both"), ("struct", "struct_only"), ("struct", "both"),
         ("named", "text_only"), ("named", "struct_only"), ("named", "both")]
data = {c: [] for c in cells}     # list of (slug, root, failing, remaining)
for p in jl(R + "analysis/formal/pairs.jsonl"):
    if not p.get("complete"):
        continue
    for key, cls in cells:
        if p["class"] != cls:
            continue
        cell = (p.get("keys") or {}).get(key, {}).get("any")
        if not cell or not cell.get("compared"):
            continue
        fails = bool(cell.get("violations"))
        ks = kinds.get((key, p["pair_id"]), set())
        if fails and not ks:
            raise SystemExit("failing pair without a violation row: %s" % p["pair_id"])
        data[(key, cls)].append((p["slug"], p["root_id"], fails, bool(ks - BENIGN)))

def summarize(rows, idx):
    by = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for slug, root, f, r in rows:
        c = by[slug][root]; c[0] += (f, r)[idx]; c[1] += 1
    fail_states = sum(1 for s in by.values() for c in s.values() if c[0])
    fail_projects = sum(1 for s in by.values() if any(c[0] for c in s.values()))
    nf = sum(c[0] for s in by.values() for c in s.values()); n = sum(c[1] for s in by.values() for c in s.values())
    eq = sum(sum(c[0] / c[1] for c in s.values()) / len(s) for s in by.values()) / len(by)
    rng = random.Random(SEED)
    slugs = sorted(by); lists = {s: [tuple(c) for _, c in sorted(by[s].items())] for s in slugs}
    pooled = []
    for _ in range(REPS):
        F = N = 0
        for s in (rng.choice(slugs) for _ in slugs):
            L = lists[s]
            for _ in L:
                f, m = L[rng.randrange(len(L))]; F += f; N += m
        pooled.append(F / N)
    pooled.sort()
    return {"pairs": n, "states": sum(len(s) for s in by.values()), "projects": len(by),
            "failing": nf, "failing_states": fail_states, "failing_projects": fail_projects,
            "share": nf / n, "cluster_95": [pooled[int(0.025 * REPS)], pooled[int(0.975 * REPS) - 1]],
            "equal_weight_share": eq}

out = {"label": "post hoc", "seed": SEED, "replicates": REPS, "cells": {}, "instances": {"|".join(k): n for k, n in sorted(instances.items())}}
for c in cells:
    out["cells"]["|".join(c)] = {"all_failures": summarize(data[c], 0), "remaining": summarize(data[c], 1)}
def weighted(key, classes, idx):
    num = den = 0.0
    for cls in classes:
        s = out["cells"][key + "|" + cls]["all_failures" if idx == 0 else "remaining"]
        w = POP_BOTH / s["pairs"] if cls == "both" else 1.0
        num += w * s["failing"]; den += w * s["pairs"]
    return num / den
out["weighted_by_population"] = {k: {"failing": weighted(k, cl, 0), "remaining": weighted(k, cl, 1)}
                                 for k, cl in (("text", ("text_only", "both")), ("struct", ("struct_only", "both")),
                                               ("named", ("text_only", "struct_only", "both")))}
json.dump(out, open(OUT, "w"), indent=1)
for c, v in out["cells"].items():
    for lab in ("all_failures", "remaining"):
        s = v[lab]
        print(f"{c:18} {lab:12} pairs {s['pairs']:6} st {s['states']:4} pr {s['projects']:2} | fail {s['failing']:6} st {s['failing_states']:4} pr {s['failing_projects']:2} | "
              f"{100*s['share']:.2f}% [{100*s['cluster_95'][0]:.2f}, {100*s['cluster_95'][1]:.2f}] eq {100*s['equal_weight_share']:.2f}%")
print(json.dumps(out["weighted_by_population"]))
