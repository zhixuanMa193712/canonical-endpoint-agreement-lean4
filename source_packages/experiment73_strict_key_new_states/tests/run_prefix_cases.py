"""Check on real Lean that a composed step gives the state of its tactics run one after the other.

Exp73 executes steps of two or three tactics as one parenthesized tactic sequence (compose in
experiment73_protocol.py), with the unchanged Exp69 worker. For each case below, the worker runs
at a root of tests/ContinuationCases.lean
- the first tactics as a branch and the last one as its continuation, and
- all of them composed as one branch.
The two must agree on the strict outcome, the goal count, and the printed, structural and named
states. A tactic with a trailing comment checks that compose protects the rest of the sequence.

Usage: python3 tests/run_prefix_cases.py WORKER.lean OUT_DIR [--lean CMD]
Exits non-zero when a case disagrees.
"""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from experiment73_protocol import compose, step_ok  # noqa: E402

ROOTS = {  # name: (anchor before the root tactic, root tactic, declaration)
    "names": ("theorem cc_names (p q : Prop) : p → q → p := by\n  ", "intro x y", "cc_names"),
    "instances": ("theorem cc_instances (a b : Nat) : a + b = b + a := by\n  ", "omega", "cc_instances"),
    "goals": ("theorem cc_goals (p q : Prop) (hp : p) (hq : q) : p ∧ q := by\n  ", "constructor", "cc_goals"),
    "data": ("def cc_data (n : Nat) : Nat × Nat := by\n  ", "constructor", "cc_data"),
    "order": ("theorem cc_order : ∃ n : Nat, n + 0 = n := by\n  ", "exact ⟨0, rfl⟩", "cc_order"),
}
CASES = [  # root, tactics run one after the other
    ("names", ["intro x y", "exact x"]), ("names", ["intro x y", "clear y"]), ("names", ["intro x y", "revert x"]),
    ("names", ["intro x y", "exact a"]), ("names", ["intro x y", "intro z"]), ("names", ["intro a b", "assumption"]),
    ("names", ["intro x y -- a comment", "exact x"]), ("names", ["intro x y", "clear y", "exact x"]),
    ("names", ["intro x y", "clear y", "revert x"]),
    ("instances", ["show @HAdd.hAdd Nat Nat Nat ⟨Nat.add⟩ a b = b + a", "omega"]),
    ("instances", ["show @HAdd.hAdd Nat Nat Nat ⟨Nat.add⟩ a b = b + a", "simp"]),
    ("instances", ["show @HAdd.hAdd Nat Nat Nat ⟨Nat.add⟩ a b = b + a", "dsimp only"]),
    ("instances", ["show @HAdd.hAdd Nat Nat Nat instHAdd a b = b + a", "simp only [Nat.add_comm]"]),
    ("goals", ["constructor", "exact hp"]), ("goals", ["constructor", "case left => exact hp"]),
    ("goals", ["constructor", "all_goals assumption"]), ("goals", ["refine ⟨?_, ?_⟩", "exact hp"]),
    ("goals", ["constructor", "exact hp", "exact hq"]), ("goals", ["apply And.intro", "skip"]),
    ("data", ["constructor", "exact n"]), ("data", ["constructor", "rfl"]), ("data", ["constructor", "exact n", "exact 0"]),
    ("order", ["skip", "refine ⟨_, ?_⟩"]), ("order", ["skip", "exists 0"]), ("order", ["refine ⟨?_, ?_⟩", "exact 0"]),
]


def h(value):
    return None if value is None else hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def outcome(step):
    ok = step_ok(step)
    return {"ok": ok, "goals": step.get("goalCount") if ok else None,
            "text": h(step.get("afterText")) if ok else None, "struct": h(step.get("afterStruct")) if ok else None,
            "named": h(step.get("afterNamed")) if ok else None}


def run(worker: Path, out_dir: Path, lean: list[str]) -> dict:
    source = HERE / "ContinuationCases.lean"
    data = source.read_bytes()
    out_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for name, (anchor, tactic, decl) in ROOTS.items():
        mine = [c for c in CASES if c[0] == name]
        a = anchor.encode()
        start = data.index(a) + len(a)
        end = start + len(tactic.encode())
        branches = []
        for _, tactics in mine:
            branches.append({"tactic": compose(tactics[:-1]), "continuations": [tactics[-1]]})
            branches.append({"tactic": compose(tactics), "continuations": []})
        req = {"mode": "continue", "source": str(source), "targetPos": start, "targetEndPos": end,
               "output": str(out_dir / f"{name}.jsonl"), "declName": decl, "branches": branches}
        (out_dir / f"{name}.request.json").write_text(json.dumps(req, ensure_ascii=False), encoding="utf-8")
        proc = subprocess.run(lean + ["--run", str(worker), str(out_dir / f"{name}.request.json")],
                              cwd=HERE, capture_output=True, text=True)
        if proc.returncode != 0:
            raise SystemExit(f"{name}: worker failed\n{proc.stderr[-3000:]}")
        lines = [json.loads(x) for x in (out_dir / f"{name}.jsonl").read_text(encoding="utf-8").splitlines() if x]
        branch_lines = [x for x in lines if x.get("kind") == "branch"]
        for k, (_, tactics) in enumerate(mine):
            first, whole = branch_lines[2 * k], branch_lines[2 * k + 1]
            if outcome(first["branch"])["ok"] and first["continued"]:
                stepwise = outcome(first["continuations"][0])
            else:
                stepwise = {"ok": False, "goals": None, "text": None, "struct": None, "named": None}
            composed = outcome(whole["branch"])
            results.append({"root": name, "tactics": tactics, "composed_tactic": compose(tactics),
                            "stepwise": stepwise, "composed": composed, "agree": stepwise == composed})
    return {"cases": results, "agree": sum(r["agree"] for r in results), "total": len(results),
            "all_agree": all(r["agree"] for r in results)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("worker")
    parser.add_argument("out")
    parser.add_argument("--lean", default="lean", help="command that runs Lean, e.g. 'lake env lean'")
    args = parser.parse_args()
    got = run(Path(args.worker).resolve(), Path(args.out).resolve(), args.lean.split())
    Path(args.out, "prefix_cases.json").write_text(json.dumps(got, indent=1, ensure_ascii=False), encoding="utf-8")
    for r in got["cases"]:
        if not r["agree"]:
            print("DIFFERS", r["root"], r["tactics"], r["stepwise"], r["composed"])
    print(f"EXP73 PREFIX CASES {got['agree']}/{got['total']} AGREE")
    raise SystemExit(0 if got["all_agree"] else 1)
