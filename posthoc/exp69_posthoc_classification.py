"""Post hoc classification of the safety-test failures of Exp69 fix1 (Online Resource 1, Section S11.4).

Reads the exported results of Exp69 fix1 and executes no Lean code. For every failure of the safety
condition it decides whether it is
  * an idle step: a next tactic succeeds on one state only and its result has the same key as the
    state it started from (`success_differs_stutter`), or
  * a difference in numbering: both results exist, they differ under the key, and their printed
    texts become equal once `_proof_N`, `_auxLemma.N`, `_fvar.N`, `?u.N`, `?m.N` and `_uniq.N` are
    replaced by one placeholder (`result_differs_numbering_only`).
A pair counts as remaining when at least one of its failures is of neither kind. The script also
weights the sampled pairs equal under both comparisons by the number of pairs they represent.

This classification was defined after the results had been seen and is labeled post hoc.

Usage:
    python3 exp69_posthoc_classification.py --results <extracted experiment69_key_continuation_fix1_results> \
        --out exp69_posthoc_classification.json
The directory must contain code/experiment69_key_continuation_fix1/ and artifacts/v69/key_continuation_fix1/.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

NUMBERING = re.compile(r"_proof_\d+|_auxLemma\.\d+|_fvar\.\d+|\?u\.\d+|\?m\.\d+|_uniq\.\d+")
BENIGN = {"success_differs_stutter", "result_differs_numbering_only"}
POPULATION_BOTH = 12_137  # pairs equal under both comparisons, of which 2,000 were sampled


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    base = args.results.resolve()
    sys.path.insert(0, str(base / "code" / "experiment69_key_continuation_fix1"))
    from analyze_exp69 import load_stage  # noqa: E402
    from experiment69_protocol import load_text, normalize_text, tactic_head, wilson  # noqa: E402

    root = base / "artifacts" / "v69" / "key_continuation_fix1"
    data = load_stage(root, "formal", check_locks=False)
    out = data["outcomes"]
    viol = [json.loads(l) for l in open(root / "analysis" / "formal" / "violations.jsonl")]
    summary = json.load(open(root / "analysis" / "formal" / "summary.json"))
    compared = {(r["key"], r["class"], r["group"]): r["compared_pairs"] for r in summary["cells"]}

    def step(m, t):
        return out[m]["forward"]["steps"][t]

    def branch_key(m, k):
        return (out[m]["forward"]["branch"].get("endpoint") or {}).get(f"key_{k}")

    def result_key(m, t, k):
        return (step(m, t).get("endpoint") or {}).get(f"key_{k}")

    def raw(m, t):
        e = step(m, t).get("endpoint") or {}
        return load_text(root, "state_raw", e["raw_state_sha256"]) if e.get("raw_state_sha256") else None

    def kind_of(v):
        k, t, a, b = v["key"], v["tactic"], v["a"], v["b"]
        if v["kind"] == "success_differs":
            ok = a if step(a, t)["ok"] else b
            return "success_differs_stutter" if result_key(ok, t, k) == branch_key(ok, k) else "success_differs_progress"
        na, nb = normalize_text(raw(a, t)), normalize_text(raw(b, t))
        if na != nb and NUMBERING.sub("#", na) == NUMBERING.sub("#", nb):
            return "result_differs_numbering_only"
        return "result_differs_other"

    instances = Counter()
    pairs_by_cell: dict[tuple, dict[str, set]] = defaultdict(lambda: defaultdict(set))
    remaining_heads: dict[tuple, Counter] = defaultdict(Counter)
    for v in viol:
        kd = kind_of(v)
        instances[(v["key"], v["class"], v["group"], kd)] += 1
        pairs_by_cell[(v["key"], v["class"])][v["pair_id"]].add(kd)
        if kd not in BENIGN:
            remaining_heads[(v["key"], v["class"])][tactic_head(v["tactic"])] += 1

    rows = []
    for key, classes in (("text", ("text_only", "both")), ("struct", ("struct_only", "both")),
                         ("named", ("text_only", "struct_only", "both", "all"))):
        for cls in classes:
            n = compared.get((key, cls, "any"))
            if n is None:
                continue
            merged: dict[str, set] = defaultdict(set)
            for (k, c), pp in pairs_by_cell.items():
                if k == key and (cls == "all" or c == cls):
                    for p, kinds in pp.items():
                        merged[p] |= kinds
            failing = len(merged)
            remaining = sum(1 for kinds in merged.values() if kinds - BENIGN)
            lo, hi = wilson(remaining, n)
            heads = Counter()
            for (k, c), cnt in remaining_heads.items():
                if k == key and (cls == "all" or c == cls):
                    heads.update(cnt)
            rows.append({"key": key, "class": cls, "compared_pairs": n, "failing_pairs": failing,
                         "remaining_pairs": remaining, "remaining_rate": remaining / n,
                         "remaining_wilson_95": [lo, hi], "remaining_heads_top": heads.most_common(8)})

    def get(key, cls, field):
        return next(r[field] for r in rows if r["key"] == key and r["class"] == cls)

    def weighted(key, classes):
        num_f = num_r = den = 0.0
        for cls in classes:
            n = get(key, cls, "compared_pairs")
            w = POPULATION_BOTH / n if cls == "both" else 1.0
            num_f += w * get(key, cls, "failing_pairs")
            num_r += w * get(key, cls, "remaining_pairs")
            den += w * n
        return {"pairs_represented": round(den), "failing_rate": num_f / den, "remaining_rate": num_r / den}

    result = {
        "label": "post hoc",
        "source_summary_record_sha256": summary.get("record_sha256"),
        "numbering_pattern": NUMBERING.pattern,
        "instances_by_kind": {"|".join(k): v for k, v in sorted(instances.items())},
        "pairs": rows,
        "weighted_by_population": {
            "text": weighted("text", ("text_only", "both")),
            "struct": weighted("struct", ("struct_only", "both")),
            "named": weighted("named", ("text_only", "struct_only", "both")),
        },
    }
    args.out.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n")
    for r in rows:
        print(f"{r['key']:6} {r['class']:11} failing {r['failing_pairs']:6}/{r['compared_pairs']:<6} "
              f"remaining {r['remaining_pairs']:6} {100 * r['remaining_rate']:.2f}% "
              f"[{100 * r['remaining_wilson_95'][0]:.2f}, {100 * r['remaining_wilson_95'][1]:.2f}]")
    print(json.dumps(result["weighted_by_population"], indent=1))


if __name__ == "__main__":
    main()
