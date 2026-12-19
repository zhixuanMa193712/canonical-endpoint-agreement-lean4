#!/usr/bin/env python3
"""Post hoc analysis (2 December 2026): where the duplicates among the proposals of neural provers come from.

Question
  For the fixed list, all but 1 of the 303 states with duplicates had only pairs of tactics that call
  the same procedure. This script asks whether the same holds for the proposals of the neural provers.
  It runs no tactic and reads only the archived keys.

Grouping (fixed before this script was run)
  The primary grouping is IMPLEMENTATION_GROUP_EXTENDED with tactic_head, both taken unchanged from the
  frozen protocols of Exp67 and Exp74. That mapping keeps the four groups of the fixed list (Table 5),
  adds names that call the same procedure (dsimp, simp_rw, field_simp, ... to the simplifier; rw, rwa,
  erw, nth_rw, ... to rewriting), and leaves every other name in a group of its own. It was fixed before
  the proposals were generated; no new judgement enters the primary analysis.

Sources and states
  BFS-Prover-V2 sampling and ReProver sampling (Exp67) and the 64 beams of ReProver (Exp74), at the
  first steps and the later steps of the 32-project sample (strict_frame), under the strict rule.
  The 4-project sample (case_series) is reported as point values only. A duplicate is as in Section 4.5:
  two proposals succeed, change the state, leave goals, and reach equal keys.

Measures (per state, then averaged over projects with equal weight)
  D        states with at least one duplicate group (reported before; used here as a check).
  D_cross  states at which some duplicate group contains proposals from two different groups.
  R        D_cross / D; also its project average over the states with duplicates, with a two-level
           bootstrap interval (projects, then states), 10,000 replicates, seed below.
  Pairs    each later member of a duplicate group is paired with the first member (as in the
           prespecified composition of Exp67 and Exp74) and put in the first class that fits:
             A same name, same set of names in the arguments
             B same name, different sets
             C different names, same group
             D different groups, the two sets share a name (a lemma, a hypothesis, or a variable)
             E different groups, no shared name
           A+B, C and D+E equal the prespecified same_name, same_group and cross_group counts.
  R_E      share of the states with duplicates that have a pair of class E.
  Keep-first-per-name: keep only the earliest proposal of each tactic name at a state (the fixed list
           has one tactic per name) and count again the states with duplicates and those with a pair
           from different groups. Keep-first-per-group does the same with groups.
  Baseline within each state with duplicates, the group labels of the proposals that succeed and leave
           goals are shuffled among them while the end states stay fixed, 1,000 times per state, with a
           seed derived from SEED, the source, the comparison and the state. It gives the expected
           D_cross and the expected share of cross-group pairs if groups were unrelated to end states.

Sensitivity
  text comparison instead of the stricter one; proposals with several tactics (<;>, ;, a newline, or
  first |) removed, or put in a group of their own; a broader grouping with wrappers such as
  "· ", try, all_goals removed from the head and three further families (intro/intros/rintro;
  cases/cases'/rcases/obtain; push_cast with the simplifier).

Names in the arguments
  Identifiers [^\\W\\d][\\w'.!?]* in the proposal, with trailing dots removed, minus the head, the Lean
  keywords and the tactic names in TACTIC_WORDS, and minus "_".

Wording rule (fixed in the design note before this script was run), on the first steps, stricter
comparison, project-averaged R of the three sources:
  1  all R <= 5% and every D_cross <= half its baseline: "almost all" for both kinds of candidates
  2  all R <= 25% and every D_cross <= half its baseline: "most duplicates", naming the neural provers
  3  otherwise, all R_E <= 5%: "tactics that call the same procedure or use the same lemma"
  4  otherwise: the abstract keeps its scope (standard tactics); Section 4.5 reports more varied sources.

Checks before any new value is written
  * The archived reduced rows are those of the result archives (SHA-256 below).
  * Exp67: every archived summary of the strict and the lenient rule under text and structure
    comparison is recomputed with the original code and must match, and the summaries under the
    stricter comparison must match those of posthoc_stricter_frequency_results.json.
  * Exp74: every archived summary (7 sources, 3 arms, 2 rules, 3 comparisons, 2 frames) must match.
  * For every state, the pair classes of this script, merged into same_name, same_group and
    cross_group, must equal the composition of the original measure function.

Usage
  python3 posthoc_neural_procedure.py --reduced67 DIR --reduced74 DIR --archived DIR --stricter JSON \\
      --code65 DIR --code66 DIR --code67 DIR --code74 DIR --out results.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean

sys.path.insert(0, str(Path(__file__).resolve().parent))
import posthoc_stricter_frequency as psf  # noqa: E402

ARCHIVE74 = ("reduced_exp74_fix1.jsonl.gz", "15c366647df6e378c44ecdd8bcb6d65ed5cabdeffc69b4e85a1853a0e8c2b5c2")
SEED = 20261202
PERMUTATIONS = 1000
REPLICATES = 10_000
ARMS = ("start", "middle")
SOURCES = ("bfs_sampling", "reprover_sampling", "reprover_beam64")
EXP67_MODEL = {"bfs_sampling": "bfs_prover_v2_7b", "reprover_sampling": "reprover_byt5_small"}

LEAN_KEYWORDS = {
    "at", "with", "using", "only", "fun", "by", "then", "else", "if", "do", "from", "in", "let", "show",
    "have", "match", "return", "generalizing", "says", "to", "as", "where", "Type", "Prop", "Sort",
    "λ", "assume", "is",
}
TACTIC_WORDS = {
    # the library of 32 argument-free tactics and the prespecified grouping
    "rfl", "assumption", "trivial", "contradiction", "simp", "simpa", "simp_all", "aesop", "aesop?",
    "norm_num", "linarith", "nlinarith", "positivity", "omega", "ring", "ring_nf", "decide",
    "native_decide", "solve_by_elim", "exact?", "constructor", "ext", "fun_prop", "apply_assumption",
    "tauto", "left", "right", "intro", "intros", "all_goals", "first",
    "simp?", "simpa?", "simp_all?", "dsimp", "simp_arith", "simp_rw", "field_simp", "norm_num1",
    "rw", "rwa", "rewrite", "erw", "nth_rewrite", "nth_rw", "ring1", "apply?",
    # other common tactic words that can appear inside a proposal with several tactics
    "exact", "apply", "refine", "refine'", "rintro", "cases", "cases'", "rcases", "obtain", "induction",
    "induction'", "use", "exists", "existsi", "norm_cast", "push_cast", "push_neg", "contrapose",
    "contrapose!", "by_contra", "by_contra!", "by_cases", "split", "split_ifs", "funext", "congr",
    "gcongr", "calc", "conv", "change", "specialize", "unfold", "delta", "subst", "symm", "trans",
    "exfalso", "any_goals", "try", "repeat", "focus", "classical", "on_goal", "case", "next", "exacts",
    "apply_fun", "nontriviality", "interval_cases", "fin_cases", "decide!", "infer_instance",
    "exact_mod_cast", "assumption_mod_cast", "linear_combination", "polyrith", "bound", "abel",
    "group", "noncomm_ring", "module", "field_simp", "zify", "qify", "lift", "set", "clear", "rename_i",
    "intro!", "refine!", "simp_intro", "unfold_let", "show_term",
}
COMPOSITE = re.compile(r"<;>|;|\n|\bfirst\s*\|")
IDENT = re.compile(r"[^\W\d][\w'.!?]*")
WRAPPER = re.compile(r"^\s*(?:·|\.(?=\s)|focus\b|try\b|all_goals\b|any_goals\b|classical\b|on_goal\s+-?\d+\s*=>)\s*")
BROADER_EXTRA = {"push_cast": "simplifier", "intro": "intro", "intros": "intro", "rintro": "intro",
                 "cases": "cases", "cases'": "cases", "rcases": "cases", "obtain": "cases"}
CLASSES = ("A", "B", "C", "D", "E")
MERGED = {"A": "same_name", "B": "same_name", "C": "same_group", "D": "cross_group", "E": "cross_group"}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def close(a, b) -> bool:
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(close(a[k], b[k]) for k in a)
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    return psf.close(a, b)


class Checker:
    def __init__(self):
        self.n, self.failures = 0, []

    def __call__(self, label, ours, archived):
        self.n += 1
        if not close(ours, archived):
            self.failures.append((label, ours, archived))


# --- names, groups, classes --------------------------------------------------------------

def names_in(text: str, head: str) -> frozenset:
    out = set()
    for tok in IDENT.findall(text):
        tok = tok.rstrip(".")
        if not tok or tok == head or tok in LEAN_KEYWORDS or tok in TACTIC_WORDS or set(tok) <= {"_"}:
            continue
        out.add(tok)
    return frozenset(out)


def stripped_head(text: str, tactic_head) -> str:
    s = text
    while True:
        m = WRAPPER.match(s)
        if not m or m.end() == 0:
            break
        s = s[m.end():]
    return tactic_head(s)


class Grouping:
    """How a proposal gets its name (head) and its group, for one variant of the analysis."""

    def __init__(self, variant: str, tactic_head, mapping: dict[str, str]):
        self.variant, self.tactic_head, self.mapping = variant, tactic_head, dict(mapping)
        if variant == "broader":
            self.mapping.update(BROADER_EXTRA)

    def head(self, text: str) -> str:
        if self.variant == "broader":
            return stripped_head(text, self.tactic_head)
        return self.tactic_head(text)

    def group(self, text: str, head: str) -> str:
        if self.variant == "composite_own_group" and COMPOSITE.search(text):
            return "<composite>"
        return self.mapping.get(head, head)

    def keep(self, text: str) -> bool:
        return not (self.variant == "composite_removed" and COMPOSITE.search(text))


def end_key(end: dict, rep: str) -> str:
    if rep == "both":
        return json.dumps([end["key_text"], end["key_struct"]])
    return end[f"key_{rep}"]


def pair_class(first: dict, other: dict) -> str:
    if first["head"] == other["head"]:
        return "A" if first["names"] == other["names"] else "B"
    if first["group"] == other["group"]:
        return "C"
    return "D" if first["names"] & other["names"] else "E"


def proposals(branches: list[dict], initial: dict, rep: str, g: Grouping) -> list[dict]:
    """All proposals at a state, in candidate order, with whether each is a member (as in measure())."""
    out = []
    for order, br in enumerate(branches):
        text = br["tactic"]
        if not g.keep(text):
            continue
        head = g.head(text)
        end = br["strict"].get("endpoint")
        member = bool(br["strict_success"]) and end is not None and end_key(end, rep) != end_key(initial, rep)
        out.append({"order": order, "text": text, "head": head, "group": g.group(text, head),
                    "names": names_in(text, head), "member": member,
                    "end": end_key(end, rep) if member else None,
                    "goals": end["goal_count"] if member else None})
    return out


def dup_groups(props: list[dict]) -> list[list[dict]]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for p in props:
        if p["member"]:
            groups[p["end"]].append(p)
    return [grp for grp in groups.values() if len(grp) >= 2 and grp[0]["goals"] > 0]


def keep_first(props: list[dict], key: str) -> list[dict]:
    seen, out = set(), []
    for p in props:
        if p[key] not in seen:
            seen.add(p[key])
            out.append(p)
    return out


def analyse_state(props: list[dict], rng_seed: str | None) -> dict:
    groups = dup_groups(props)
    pairs = [pair_class(grp[0], m) for grp in groups for m in grp[1:]]
    cls = Counter(pairs)
    cross = any(len({m["group"] for m in grp}) >= 2 for grp in groups)
    out = {"dup": bool(groups), "cross": cross, "class_counts": dict(cls),
           "has_E": cls["E"] > 0,
           "merged": dict(Counter(MERGED[c] for c in pairs)),
           "cross_pairs": [tuple(sorted((grp[0]["head"], m["head"]))) for grp in groups for m in grp[1:]
                           if grp[0]["group"] != m["group"]]}
    kh = dup_groups(keep_first(props, "head"))
    out["dup_keep_name"] = bool(kh)
    out["cross_keep_name"] = any(len({m["group"] for m in grp}) >= 2 for grp in kh)
    out["dup_keep_group"] = bool(dup_groups(keep_first(props, "group")))
    if groups and rng_seed is not None:
        # baseline: shuffle group labels among the members that leave goals, end states fixed
        nt = [p for p in props if p["member"] and p["goals"] > 0]
        labels = [p["group"] for p in nt]
        index = {id(p): i for i, p in enumerate(nt)}
        rng = random.Random(rng_seed)
        hits, cross_pairs, all_pairs = 0, 0, 0
        for _ in range(PERMUTATIONS):
            perm = labels[:]
            rng.shuffle(perm)
            hit = False
            for grp in groups:
                gl = [perm[index[id(m)]] for m in grp]
                if len(set(gl)) >= 2:
                    hit = True
                cross_pairs += sum(1 for x in gl[1:] if x != gl[0])
                all_pairs += len(gl) - 1
            hits += hit
        out["baseline_cross_probability"] = hits / PERMUTATIONS
        out["baseline_cross_pair_share"] = cross_pairs / all_pairs
    return out


# --- loading the records -------------------------------------------------------------------

def exp67_records(m67, r67, texts67, rows67, rows65, rows66, texts65, texts66):
    """As posthoc_stricter_frequency.exp67(), which follows analyze_exp67.assemble()."""
    panel = {}
    for source, texts, rows in (("exp65", texts65, rows65), ("exp66", texts66, rows66)):
        for r in json.loads(texts["frame/roots.json"]):
            name = f"execution/rows/{r['frame']}/{m67.safe_slug(r['slug'])}/{r['rid']}.json"
            if name in rows:
                panel[f"{source}:{r['root_id']}"] = rows[name]
    entries = [json.loads(line) for line in texts67["inputs/formal.jsonl"].splitlines() if line.strip()]
    candidate_rows = [json.loads(line) for line in texts67["candidates/formal.jsonl"].splitlines() if line.strip()]
    by_item = defaultdict(dict)
    for item in r67.work_items(entries, candidate_rows):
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
        initials = {json.dumps(r["initial_endpoint"], sort_keys=True) for r in chunk_rows if r}
        record = {"entry": entry, "model": crow["model"], "candidates": crow["candidates"], "panel": base,
                  "branches": [b for r in chunk_rows if r for b in r["branches"]],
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
    return records


def exp74_records(m74, r74, p74, texts74, rows74, texts67, rows67):
    """As analyze_exp74.exp67_records() and assemble(), reading the reduced rows."""
    entries = [json.loads(line) for line in texts74["inputs/formal.jsonl"].splitlines() if line.strip()]
    candidate_rows = [json.loads(line) for line in texts74["candidates/formal.jsonl"].splitlines() if line.strip()]
    model = p74.EXP67_RESULTS["model"]
    c67 = {r["root_id"]: r for r in (json.loads(line) for line in texts67["candidates/formal.jsonl"].splitlines()
                                     if line.strip()) if r["model"] == model}
    samples = {}
    for entry in entries:
        crow = c67.get(entry["root_id"])
        if crow is None:
            continue
        chunk_rows = []
        texts = [c["text"] for c in crow["candidates"]]
        for k in range(crow["chunks"]):
            row = rows67.get(f"execution/rows/{model}/{entry['file']}.c{k}.json")
            if row is not None and (row["candidate_order"] != p74.chunks(texts)[k] or row["root_id"] != entry["root_id"]):
                raise SystemExit(f"Exp67 row identity changed at {entry['root_id']}")
            chunk_rows.append(row)
        samples[entry["root_id"]] = {"candidates": crow["candidates"], "chunk_rows": chunk_rows}
    rows = defaultdict(dict)
    for item in r74.work_items(entries, candidate_rows):
        row = rows74.get(f"execution/rows/{item['model']}/{item['entry']['file']}.c{item['chunk_index']}.json")
        if row is not None:
            if row["candidate_order"] != item["candidates"] or row["root_id"] != item["entry"]["root_id"]:
                raise SystemExit(f"Exp74 row identity changed: {item['item_id']}")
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
        for criterion in m74.CRITERIA:
            record[f"eligible_{criterion}"] = (bool(chunk_rows) and record["consistent_initial"]
                                               and all(m74.row_eligible(r, criterion) for r in chunk_rows))
        sample = samples.get(crow["root_id"])
        if sample is not None:
            s_rows = sample["chunk_rows"]
            s_initials = {json.dumps(r.get("initial_endpoint"), sort_keys=True) for r in s_rows
                          if r and r.get("initial_endpoint") is not None}
            record["samples"] = {
                "candidates": sample["candidates"],
                "branches": [b for r in s_rows if r for b in r["branches"]],
                "initial": s_rows[0].get("initial_endpoint") if s_rows and s_rows[0] else None,
                **{f"eligible_{c}": bool(s_rows) and len(s_initials) <= 1 and all(m74.row_eligible(r, c) for r in s_rows)
                   for c in m74.CRITERIA}}
        out.append(record)
    return out


# --- checks against the archived summaries ----------------------------------------------------

def check_exp67(m67, records, archived, stricter, check):
    for frame in m67.FRAMES:
        for s in archived[frame]["summaries"]:
            ours = m67.summarize(records, s["model"], frame, s["arm"], s["criterion"], s["representation"])
            for k, v in s.items():
                if k in ("model", "arm", "criterion", "representation"):
                    continue
                check(f"exp67 {frame} {s['model']}|{s['arm']}|{s['criterion']}|{s['representation']} {k}", ours[k], v)
        for key, v in stricter["exp67"][frame]["summaries"].items():
            model, arm, rep = key.split("|")
            ours = m67.summarize(records, model, frame, arm, "strict", rep)
            for k, val in v.items():
                check(f"exp67-both {frame} {key} {k}", ours[k], val)


def check_exp74(m74, records, archived, check):
    for frame in m74.FRAMES:
        for s in archived[frame]["summaries"]:
            src = s["source"]
            ours = m74.summarize(records, src if src == m74.SAMPLES else int(src), frame, s["arm"],
                                 s["criterion"], s["representation"])
            for k, v in s.items():
                if k in ("source", "arm", "criterion", "representation"):
                    continue
                check(f"exp74 {frame} {src}|{s['arm']}|{s['criterion']}|{s['representation']} {k}", ours[k], v)


# --- the new measures --------------------------------------------------------------------------

def state_inputs(source, record, m74, width_candidates):
    """(branches, initial) at one state for one source under the strict rule, or None (as per_root())."""
    if source in EXP67_MODEL:
        if not record["eligible_strict"] or record["initial"] is None:
            return None
        return record["branches"], record["initial"], len(record["candidates"])
    if not record["eligible_strict"] or record["initial"] is None:
        return None
    mine = width_candidates(record["candidates"], 64)
    branches = [record["branches"][c["text"]] for c in mine if c["text"] in record["branches"]]
    if len(branches) != len(mine):
        return None
    return branches, record["initial"], len(mine)


def per_source_records(source, recs67, recs74):
    if source in EXP67_MODEL:
        return [r for r in recs67 if r["model"] == EXP67_MODEL[source]]
    return recs74


def run_cell(source, records, frame, arm, rep, grouping, m_measure, m74, width_candidates, check, validate,
             baseline):
    states = []
    for r in records:
        if r["entry"]["frame"] != frame or r["entry"]["arm"] != arm:
            continue
        inp = state_inputs(source, r, m74, width_candidates)
        if inp is None:
            continue
        branches, initial, b = inp
        props = proposals(branches, initial, rep, grouping)
        seed = f"{SEED}|{source}|{rep}|{grouping.variant}|{r['entry']['root_id']}" if baseline else None
        st = analyse_state(props, seed)
        st["slug"] = r["entry"]["slug"]
        st["root_id"] = r["entry"]["root_id"]
        if validate:
            m = m_measure(branches, initial, "strict", rep, b)
            check(f"composition {source}|{frame}|{arm}|{rep}|{r['entry']['root_id']}",
                  {k: v for k, v in st["merged"].items()}, {k: v for k, v in m["composition"].items() if v})
            check(f"nonterminal_positive {source}|{frame}|{arm}|{rep}|{r['entry']['root_id']}",
                  st["dup"], bool(m["nonterminal_positive"]))
        states.append(st)
    return states


def repo_mean_of(states, value, only):
    by = defaultdict(list)
    for s in states:
        if only(s):
            by[s["slug"]].append(value(s))
    return mean(mean(v) for v in by.values()) if by else None


def summarize_cell(states):
    dup = [s for s in states if s["dup"]]
    cls = Counter()
    for s in dup:
        cls.update(s["class_counts"])
    total = sum(cls.values())
    def share_in_state(c):
        return lambda s: s["class_counts"].get(c, 0) / sum(s["class_counts"].values())
    out = {
        "states": len(states), "D": len(dup), "D_cross": sum(s["cross"] for s in dup),
        "R_pooled": (sum(s["cross"] for s in dup) / len(dup)) if dup else None,
        "R_project_mean": repo_mean_of(states, lambda s: float(s["cross"]), lambda s: s["dup"]),
        "states_with_E": sum(s["has_E"] for s in dup),
        "R_E_project_mean": repo_mean_of(states, lambda s: float(s["has_E"]), lambda s: s["dup"]),
        "pairs": {c: cls[c] for c in CLASSES}, "pairs_total": total,
        "pair_share_pooled": {c: (cls[c] / total if total else None) for c in CLASSES},
        "pair_share_state_weighted": {c: repo_mean_of(states, share_in_state(c), lambda s: s["dup"]) for c in CLASSES},
        "keep_first_per_name": {"D": sum(s["dup_keep_name"] for s in states),
                                "D_cross": sum(s["cross_keep_name"] for s in states),
                                "rate_project_mean": repo_mean_of(states, lambda s: float(s["dup_keep_name"]), lambda s: True)},
        "keep_first_per_group": {"D": sum(s["dup_keep_group"] for s in states),
                                 "rate_project_mean": repo_mean_of(states, lambda s: float(s["dup_keep_group"]), lambda s: True)},
        "dup_rate_project_mean": repo_mean_of(states, lambda s: float(s["dup"]), lambda s: True),
        "baseline_expected_D_cross": (sum(s["baseline_cross_probability"] for s in dup)
                                      if dup and "baseline_cross_probability" in dup[0] else None),
        "baseline_expected_cross_pair_share": (sum(s["baseline_cross_pair_share"] * sum(s["class_counts"].values())
                                                   for s in dup) / total)
                                              if total and "baseline_cross_pair_share" in dup[0] else None,
        "observed_cross_pair_share": ((cls["D"] + cls["E"]) / total) if total else None,
    }
    out["observed_over_expected_D_cross"] = (out["D_cross"] / out["baseline_expected_D_cross"]
                                             if out["baseline_expected_D_cross"] else None)
    pairs = Counter()
    for s in dup:
        pairs.update(s["cross_pairs"])
    out["top_cross_name_pairs"] = [[a, b, n] for (a, b), n in pairs.most_common(15)]
    return out


def bootstrap_R(m67, states_by_arm, seed):
    cells = {}
    for arm, states in states_by_arm.items():
        for name, value in (("R", lambda s: float(s["cross"])), ("R_E", lambda s: float(s["has_E"]))):
            by = defaultdict(list)
            for s in states:
                by[s["slug"]].append((s["dup"], value(s)))
            cells[f"{arm}|{name}"] = dict(by)
    draws = m67.bootstrap(cells, seed, REPLICATES)
    return {name: m67.interval(draws[name]) for name in sorted(cells)}


def wording_rule(primary):
    first = [primary[s]["start"] for s in SOURCES]
    rs = [c["R_project_mean"] for c in first]
    half = all(c["D_cross"] <= 0.5 * c["baseline_expected_D_cross"] for c in first)
    if all(r <= 0.05 for r in rs) and half:
        return 1
    if all(r <= 0.25 for r in rs) and half:
        return 2
    if all(c["R_E_project_mean"] <= 0.05 for c in first):
        return 3
    return 4


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for a in ("reduced67", "reduced74", "archived", "stricter", "code65", "code66", "code67", "code74", "out"):
        p.add_argument("--" + a, required=True)
    args = p.parse_args()
    for d in (args.code65, args.code66, args.code67, args.code74):
        sys.path.insert(0, str(Path(d).resolve()))
    import analyze_exp67 as m67
    import run_exp67 as r67
    import experiment67_protocol as p67
    import analyze_exp74 as m74
    import run_exp74 as r74
    import experiment74_protocol as p74

    if p67.IMPLEMENTATION_GROUP_EXTENDED != p74.IMPLEMENTATION_GROUP_EXTENDED:
        raise SystemExit("the prespecified groupings of Exp67 and Exp74 differ")
    for t in ("simp [h]", "rw[foo]", "nth_rw 2 [x]", "  exact?  ", "", "(foo)"):
        if p67.tactic_head(t) != p74.tactic_head(t):
            raise SystemExit("tactic_head differs between Exp67 and Exp74")
    if p74.EXP67_RESULTS["sha256"] != psf.ARCHIVES["exp67"][1]:
        raise SystemExit("Exp74 does not read the Exp67 archive used here")

    red67, red74, arc = Path(args.reduced67), Path(args.reduced74), Path(args.archived)
    _, t65, rows65 = psf.load_reduced(red67 / psf.ARCHIVES["exp65"][0], psf.ARCHIVES["exp65"][1])
    _, t66, rows66 = psf.load_reduced(red67 / psf.ARCHIVES["exp66"][0], psf.ARCHIVES["exp66"][1])
    _, t67, rows67 = psf.load_reduced(red67 / psf.ARCHIVES["exp67"][0], psf.ARCHIVES["exp67"][1])
    _, t74, rows74 = psf.load_reduced(red74 / ARCHIVE74[0], ARCHIVE74[1])
    a67 = json.loads((arc / "archived_summary_exp67.json").read_text())
    a74 = json.loads((arc / "archived_summary_exp74_fix1.json").read_text())
    stricter = json.loads(Path(args.stricter).read_text())

    recs67 = exp67_records(m67, r67, t67, rows67, rows65, rows66, t65, t66)
    recs74 = exp74_records(m74, r74, p74, t74, rows74, t67, rows67)

    check = Checker()
    check_exp67(m67, recs67, a67, stricter, check)
    check_exp74(m74, recs74, a74, check)
    n_archived = check.n

    base = Grouping("prespecified", p74.tactic_head, p74.IMPLEMENTATION_GROUP_EXTENDED)
    measures = {"bfs_sampling": m67.measure, "reprover_sampling": m67.measure, "reprover_beam64": m74.measure}
    states = {}
    for source in SOURCES:
        recs = per_source_records(source, recs67, recs74)
        for frame in p67.FRAMES:
            for arm in ARMS:
                for rep in ("both", "text", "struct"):
                    states[(source, frame, arm, rep, "prespecified")] = run_cell(
                        source, recs, frame, arm, rep, base, measures[source], m74, p74.width_candidates,
                        check, validate=True, baseline=(frame == "strict_frame" and rep != "struct"))
    if check.failures:
        for f in check.failures[:40]:
            print("MISMATCH", f)
        raise SystemExit(f"{len(check.failures)} of {check.n} checks failed")
    n_states_checked = check.n - n_archived

    variants = {v: Grouping(v, p74.tactic_head, p74.IMPLEMENTATION_GROUP_EXTENDED)
                for v in ("composite_removed", "composite_own_group", "broader")}
    for source in SOURCES:
        recs = per_source_records(source, recs67, recs74)
        for arm in ARMS:
            for v, g in variants.items():
                states[(source, "strict_frame", arm, "both", v)] = run_cell(
                    source, recs, "strict_frame", arm, "both", g, None, m74, p74.width_candidates, check,
                    validate=False, baseline=False)

    results = {}
    for key, sts in states.items():
        source, frame, arm, rep, variant = key
        results.setdefault(frame, {}).setdefault(variant, {}).setdefault(rep, {}).setdefault(source, {})[arm] = \
            summarize_cell(sts)
    intervals = {}
    for i, source in enumerate(SOURCES):
        for rep in ("both", "text"):
            intervals[f"{source}|{rep}"] = bootstrap_R(
                m67, {arm: states[(source, "strict_frame", arm, rep, "prespecified")] for arm in ARMS}, SEED + i)
    primary = results["strict_frame"]["prespecified"]["both"]
    script = Path(__file__).resolve()
    value = {
        "post_hoc": True, "date": "2026-12-02", "script_sha256": sha256(script),
        "archives_sha256": {**{k: v[1] for k, v in psf.ARCHIVES.items()}, "exp74": ARCHIVE74[1]},
        "archived_summaries_sha256": {f: sha256(arc / f) for f in ("archived_summary_exp67.json",
                                                                   "archived_summary_exp74_fix1.json")},
        "stricter_results_sha256": sha256(Path(args.stricter)),
        "reproduced_archived_values": n_archived, "state_level_checks": n_states_checked,
        "grouping": {"source": "IMPLEMENTATION_GROUP_EXTENDED of the frozen Exp67 and Exp74 protocols",
                     "mapping": p74.IMPLEMENTATION_GROUP_EXTENDED, "broader_extra": BROADER_EXTRA},
        "seed": SEED, "permutations": PERMUTATIONS, "replicates": REPLICATES,
        "results": results, "intervals": intervals, "wording_rule": wording_rule(primary),
    }
    Path(args.out).write_text(json.dumps(value, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
    print(json.dumps({"reproduced_archived_values": n_archived, "state_level_checks": n_states_checked,
                      "wording_rule": value["wording_rule"], "out": args.out}))


if __name__ == "__main__":
    main()
