"""Run the Exp69 worker on tests/ContinuationCases.lean and print what it records.

Usage: python3 tests/run_continuation_cases.py WORKER.lean OUT_DIR [--expected FILE] [--lean CMD]
With --expected, compares with the expected records and exits non-zero on a difference.
"""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAMES_CONT = ["exact x", "exact a", "clear x", "revert x", "clear y", "exact y", "assumption", "trivial",
              "intro z", "sorry", "skip"]
INST_CONT = ["omega", "exact Nat.add_comm a b", "rfl", "simp", "decide", "skip", "exact (Nat.add_comm a b)",
             "dsimp only", "unfold HAdd.hAdd", "simp only [Nat.add_comm]"]
GOALS_CONT = ["exact hp", "case left => exact hp", "case right => exact hq", "exact hq", "assumption",
              "constructor", "all_goals assumption", "skip"]
DATA_CONT = ["exact n", "exact 0", "rfl", "all_goals exact n", "skip"]
ORDER_CONT = ["refine ⟨_, ?_⟩", "refine ⟨?_, ?_⟩", "constructor", "exists 0", "apply Exists.intro", "skip"]
CASES = [  # name, anchor (text before the root tactic), root tactic, declaration, branches
    ("names", "theorem cc_names (p q : Prop) : p → q → p := by\n  ", "intro x y", "cc_names",
     [("intro x y", NAMES_CONT), ("intro a b", NAMES_CONT), ("intros", NAMES_CONT), ("intro x z", NAMES_CONT),
      ("intro x y", NAMES_CONT[::-1])]),
    ("instances", "theorem cc_instances (a b : Nat) : a + b = b + a := by\n  ", "omega", "cc_instances",
     [("show @HAdd.hAdd Nat Nat Nat ⟨Nat.add⟩ a b = b + a", INST_CONT),
      ("show @HAdd.hAdd Nat Nat Nat ⟨fun x y => Nat.add x y⟩ a b = b + a", INST_CONT),
      ("show a + b = @HAdd.hAdd Nat Nat Nat ⟨Nat.add⟩ b a", INST_CONT),
      ("show @HAdd.hAdd Nat Nat Nat instHAdd a b = b + a", INST_CONT),
      ("rw [Nat.add_comm]", INST_CONT), ("omega", INST_CONT), ("exact bogus", INST_CONT)]),
    ("goals", "theorem cc_goals (p q : Prop) (hp : p) (hq : q) : p ∧ q := by\n  ", "constructor", "cc_goals",
     [("constructor", GOALS_CONT), ("refine ⟨?_, ?_⟩", GOALS_CONT), ("apply And.intro", GOALS_CONT)]),
    ("data", "def cc_data (n : Nat) : Nat × Nat := by\n  ", "constructor", "cc_data",
     [("constructor", DATA_CONT), ("refine (?_, ?_)", DATA_CONT)]),
    ("order", "theorem cc_order : ∃ n : Nat, n + 0 = n := by\n  ", "exact ⟨0, rfl⟩", "cc_order",
     [("skip", ORDER_CONT), ("skip", ORDER_CONT[::-1]), ("refine ⟨?_, ?_⟩", ORDER_CONT), ("refine ⟨?_, ?_⟩", ORDER_CONT[::-1])]),
]
STEP_FIELDS = ("parseOk", "threw", "goalCount", "errorMessages", "proofHasSorry", "selfReference",
               "recursiveSelfUse", "kernelChecked", "kernelOk", "mainGoalNames")


def h(value):
    return None if value is None else hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def order_check(result):
    """The same branch with its continuations in another order must record the same outcomes."""
    bad = []
    for name, case in result.items():
        seen = {}
        for b in case["branches"]:
            if b["tactic"] in seen and seen[b["tactic"]] != b["continuations"]:
                bad.append(f"{name}: {b['tactic']}")
            seen.setdefault(b["tactic"], b["continuations"])
    return bad


def compact(step):
    out = {k: step.get(k) for k in STEP_FIELDS}
    out.update({"text": h(step.get("afterText")), "struct": h(step.get("afterStruct")),
                "named": h(step.get("afterNamed")), "error_class": None if step.get("error") is None
                else ("parse" if step["error"].startswith("parse:") else "tactic")})
    return out


def run(worker, out_dir, lean):
    source = HERE / "ContinuationCases.lean"
    data = source.read_bytes()
    out_dir.mkdir(parents=True, exist_ok=True)
    result = {}
    for name, anchor, tactic, decl, branches in CASES:
        a = anchor.encode()
        assert data.count(a) == 1, name
        start = data.index(a) + len(a)
        end = start + len(tactic.encode())
        assert data[start:end].decode() == tactic, name
        req = {"mode": "continue", "source": str(source), "targetPos": start, "targetEndPos": end,
               "output": str(out_dir / f"{name}.jsonl"), "declName": decl,
               "branches": [{"tactic": t, "continuations": c} for t, c in branches]}
        (out_dir / f"{name}.request.json").write_text(json.dumps(req, ensure_ascii=False), encoding="utf-8")
        proc = subprocess.run(lean + ["--run", str(worker), str(out_dir / f"{name}.request.json")],
                              cwd=HERE, capture_output=True, text=True)
        if proc.returncode != 0:
            raise SystemExit(f"{name}: worker failed\n{proc.stderr[-3000:]}")
        lines = [json.loads(x) for x in (out_dir / f"{name}.jsonl").read_text(encoding="utf-8").splitlines() if x]
        root, branch_lines, end_line = lines[0], lines[1:-1], lines[-1]
        assert root["kind"] == "root" and end_line["kind"] == "end", name
        result[name] = {
            "found": root["targetFound"], "authored": compact(root["authored"]),
            "before": {"text": h(root["beforeText"]), "struct": h(root["beforeStruct"]), "named": h(root["beforeNamed"])},
            "branches": [{"tactic": b["branch"]["tactic"], "branch": compact(b["branch"]), "continued": b["continued"],
                          "continuations": {c["tactic"]: compact(c) for c in b["continuations"]}}
                         for b in branch_lines],
        }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("worker")
    parser.add_argument("out")
    parser.add_argument("--expected")
    parser.add_argument("--lean", default="lean", help="command that runs Lean, e.g. 'lake env lean'")
    args = parser.parse_args()
    got = run(Path(args.worker).resolve(), Path(args.out).resolve(), args.lean.split())
    differing = order_check(got)
    if differing:
        print("ORDER DIFFERS", differing)
        raise SystemExit(1)
    if args.expected:
        want = json.loads(Path(args.expected).read_text(encoding="utf-8"))
        if got != want:
            for name in want:
                if got.get(name) != want[name]:
                    print(f"DIFFERS {name}")
            raise SystemExit(1)
        print("EXP69 CONTINUATION CASES MATCH")
    else:
        print(json.dumps(got, indent=1, ensure_ascii=False))
