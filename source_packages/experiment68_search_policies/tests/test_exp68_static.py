"""Static tests of the Exp68 package. No Lean and no LeanDojo are needed.

The expected values of the Exp62 primitives (endpoint key, tactic head,
candidate order, the four Exp62 child policies, the Wilson bound) were computed
with experiment62_protocol.py of the Exp62 fix1 bundle on the synthetic inputs
below. If the Exp62 package is next to this one, it is also compared directly.
Run: python3 tests/test_exp68_static.py
"""
from __future__ import annotations

import hashlib
import importlib
import json
import py_compile
import sys
import tempfile
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGE))

import experiment68_protocol as p  # noqa: E402
import experiment68_source as src  # noqa: E402

EXPECTED = {
    "choose": "cc57ed3bcf60a3be1e2b547c1d494a1158368d32a66c59e60143374bce0be4df",
    "keys": "d585541a9876fa12560ea8a32a939481cfeacc0ce6059b0e3c77b4c313da49db",
    "heads": "08b23ecc9813c4d1412c3965875a905f116f32494e68c9e22c1de09d0b7605bd",
    "order": "cca8ec382a3d238f2b87ddb0a1bc4daac5e5793e3459fcceb1c1f1e57946f27e",
    "wilson": [0.040559499465846936, 0.1116202856268005, 0.10634435075531097],
}
# The frame built from the Exp62 fix1 archive and LeanDojo Benchmark 4 (deterministic).
EXPECTED_FRAME = {
    "targets_formal_sha256": "fbdb9494c8bb2a6f4a2ce556b1033577ee1904223b0593eac313361e9f3c57e1",
    "targets_pilot_sha256": "76239f52a8d6d22581ee3cc658d03fa6a0f3b58aa267949be68f04aecf1fae2b",
}

TACTICS = ["simp", "simp_all", "aesop", "rfl", "norm_num", "ring_nf", "linarith", "omega", "decide",
           "simp only [foo]", "exact h", "intro x", "constructor", "ext x", "cases h", "induction n"]
GOAL_TEXTS = ["x : ℕ\n⊢ x + 0 = x", "  a   b : α\n\n h✝ : a = b\n⊢ b = a  ",
              "case h\nx✝¹ : ?m.123\n⊢ _uniq.45 = _let_match.7", "\r\nα : Type u_1\r\n⊢   True\r\n", ""]
PANEL = ["trivial", "simp_all", "simp only", "aesop", "rfl", "norm_num", "witness_a", "witness_b"]
HEAD_INPUTS = ["simp [a]", "  rw[h]", "exact (foo)", "{ simp }", "·simp", "a;b", "", "nlinarith [sq_nonneg (a - b)]"]
EXP62_POLICIES = ("full", "effect_aware", "head_dedup", "fixed_budget_random")


def h(*parts: object) -> str:
    return hashlib.sha256("\0".join(map(str, parts)).encode()).hexdigest()


def sha(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def children_sets() -> list[tuple[str, str, list[dict]]]:
    out = []
    for case in range(40):
        n = case % 13
        rows = []
        for i in range(n):
            tactic = TACTICS[(case * 7 + i * 3) % len(TACTICS)] + ("" if i % 3 else f" -- {case}")
            key = h("key", case, (i * (case % 4 + 1)) % max(1, n // 2 + 1))
            rows.append({"child_index": i, "tactic": tactic, "head": tactic.split()[0], "endpoint_key": key,
                         "state_text_sha256": h("state", case, i % 3)})
        out.append((f"target{case % 5}", h("node", case), rows))
    return out


def check(condition: bool, label: str) -> None:
    if not condition:
        raise AssertionError(label)
    print(f"ok  {label}")


def test_files() -> None:
    for name in p.PACKAGE_FILES:
        path = PACKAGE / name
        check(path.is_file(), f"package file present: {name}")
        if name.endswith(".py"):
            with tempfile.TemporaryDirectory() as tmp:
                py_compile.compile(str(path), cfile=str(Path(tmp) / "x.pyc"), doraise=True)
    listed = set(p.PACKAGE_FILES) | {"PACKAGE_MANIFEST.json"}
    present = {str(x.relative_to(PACKAGE)) for x in PACKAGE.rglob("*") if x.is_file()
               and "__pycache__" not in x.parts and x.suffix != ".pyc"}
    check(present <= listed, f"no unlisted file in the package: {sorted(present - listed)}")


def test_exp62_primitives() -> None:
    selections = [{pol: [r["child_index"] for r in p.choose_children(pol, rows, t, node)] for pol in EXP62_POLICIES}
                  for t, node, rows in children_sets()]
    check(sha(selections) == EXPECTED["choose"], "the four Exp62 child policies select as in Exp62")
    check(sha([[p.normalize_goal_text(x), p.endpoint_key(x)] for x in GOAL_TEXTS]) == EXPECTED["keys"],
          "text48_v1 endpoint key as in Exp62")
    check(sha([p.tactic_head(x) for x in HEAD_INPUTS]) == EXPECTED["heads"], "tactic head as in Exp62")
    check(sha([p.ordered_candidates(PANEL, w) for w in (None, "witness_a", "witness_b", "trivial", "absent")])
          == EXPECTED["order"], "witness at rank four as in Exp62")
    check([p.wilson_upper(0, 64), p.wilson_upper(3, 64), p.wilson_upper(5, 93)] == EXPECTED["wilson"],
          "one-sided Wilson bound as in Exp62")
    check(p.RANDOM_POLICY_SEED == 620054 and p.MAX_TACTIC_INVOCATIONS == 768 and p.MAX_EXPANDED_NODES == 32
          and p.MAX_SEARCH_DEPTH == 6 and p.POLICY_TIMEOUT_SECONDS == 240 and p.TACTIC_TIMEOUT_SECONDS == 30,
          "Exp62 budgets and the fixed_budget_random seed")
    exp62_dir = p.MZX_ROOT / "experiment62_multistep_solvable_search_fix1"
    if (exp62_dir / "experiment62_protocol.py").is_file():
        sys.path.insert(0, str(exp62_dir))
        p62 = importlib.import_module("experiment62_protocol")
        same = all([r["child_index"] for r in p.choose_children(pol, rows, t, node)]
                   == [r["child_index"] for r in p62.choose_children(pol, rows, t, node)]
                   for t, node, rows in children_sets() for pol in EXP62_POLICIES)
        check(same and all(p.endpoint_key(x) == p62.endpoint_key(x) for x in GOAL_TEXTS),
              "direct comparison with the Exp62 package next to this one")
    else:
        print("--  Exp62 package not next to this one; compared with the recorded values only")


def test_new_policies() -> None:
    for t, node, rows in children_sets():
        effect = p.choose_children("effect_aware", rows, t, node)
        rr = p.choose_children("random_representative", rows, t, node)
        groups = p.key_groups(rows)
        assert [r["endpoint_key"] for r in rr] == [r["endpoint_key"] for r in effect]
        assert all(any(r is m for m in g) for r, g in zip(rr, groups))
        assert p.choose_children("global_merge", rows, t, node, set()) == effect
        seen = {rows[0]["endpoint_key"]} if rows else set()
        gm = p.choose_children("global_merge", rows, t, node, seen)
        assert [r["endpoint_key"] for r in gm] == [r["endpoint_key"] for r in effect if r["endpoint_key"] not in seen]
        assert p.choose_children("random_representative", rows, t, node) == rr  # deterministic
    singletons = [{"child_index": i, "tactic": f"t{i}", "head": "t", "endpoint_key": f"k{i}",
                   "state_text_sha256": "s"} for i in range(5)]
    check(p.choose_children("random_representative", singletons, "x", "y") == singletons,
          "random_representative equals effect_aware when no key is shared")
    moved = sum(p.choose_children("random_representative", rows, t, node)
                != p.choose_children("effect_aware", rows, t, node) for t, node, rows in children_sets())
    check(moved > 0, f"random_representative keeps another member in {moved} of 40 synthetic nodes")
    try:
        p.choose_children("global_merge", singletons, "x", "y")
        raise AssertionError("global_merge without the global set must fail")
    except ValueError:
        pass
    check(True, "global_merge keeps a key only once in the search")
    orders = {tuple(p.policy_order(f"t{i}")) for i in range(60)}
    check(all(sorted(o) == sorted(p.POLICIES) for o in orders) and len(orders) == len(p.POLICIES),
          "the policy order is one of the six rotations")


SOURCE = '''import Mathlib.Data.Nat.Basic

/-- A doc comment with := by inside. -/
theorem foo (n : ℕ) (h : n = n := by rfl) : n + 0 = n := by
  -- a comment := by
  simp

theorem «bar baz» : "a := by" = "a := by" := by rfl

def f : ℕ := 3
'''


def test_source() -> None:
    new = src.replace_proof(SOURCE, (4, 1), (6, 7), ["rw [Nat.add_zero]", "ring_nf\n    at h ⊢"], "foo")
    check(":= by rfl) : n + 0 = n := by\n  rw [Nat.add_zero]\n  ring_nf\n      at h ⊢\n\ntheorem" in new,
          "the proof after the statement is replaced; a default argument by-block is skipped")
    check(new.endswith("def f : ℕ := 3\n\n#print axioms foo\n"), "#print axioms appended")
    new2 = src.replace_proof(SOURCE, (8, 1), (8, 51), ["simp"], "bar baz")
    check('"a := by" = "a := by" := by\n  simp' in new2 and "#print axioms «bar baz»" in new2,
          "strings are skipped and the name is escaped")
    check(src.lean_name("_private.Mathlib.X.0.foo") is None, "private names are not printed")
    try:
        src.replace_proof(SOURCE, (10, 1), (10, 15), ["simp"], "f")
        raise AssertionError("a term body must be reported")
    except src.ProofLocationError:
        check(True, "a body that is not a by block is reported")
    ok = "foo.lean:1:0: warning: unused variable\n'foo' depends on axioms: [propext,\n Quot.sound]\n"
    check(src.lean_verdict(0, ok, "foo")["verified"] is True, "a clean compile is verified")
    for out, label in (("x.lean:4:2: error: unsolved goals\n'foo' depends on axioms: [propext]", "error"),
                       ("x.lean:4:0: warning: declaration uses 'sorry'\n'foo' depends on axioms: [sorryAx]", "sorry"),
                       ("'foo' depends on axioms: [propext,\n sorryAx]", "sorryAx on a later line"),
                       ("", "no axioms line")):
        check(src.lean_verdict(0, out, "foo")["verified"] is False, f"not verified: {label}")
    check(src.lean_verdict(1, ok, "foo")["verified"] is False, "not verified: nonzero exit")
    import audit_exp68 as audit
    for tactics in (["simp"], ["ext x\n  simp", "exact h"], ["a\n\n   b  ", "c"]):
        assert audit.independent_render(tactics) == src.render_tactics(tactics)
    for out in (ok, "x.lean:4:2: error: e\n'foo' depends on axioms: [propext]", "'foo' depends on axioms: [propext,\n sorryAx]"):
        assert audit.independent_verdict(0, out, False) == src.lean_verdict(0, out, "foo")["verified"]
    check(True, "the audit renders and judges as the recompilation does")


def test_frame() -> None:
    receipt = p.ARTIFACT_ROOT / "frame/receipt.json"
    if not receipt.is_file():
        print("--  frame not built yet; its SHA-256 is checked after build_exp68_targets.py")
        return
    value = p.read_json(receipt)
    for key, expected in EXPECTED_FRAME.items():
        check(value[key] == expected and p.file_sha256(p.ARTIFACT_ROOT / "frame" / key.replace("_sha256", ".jsonl")) == expected,
              f"frame {key} as built offline")


if __name__ == "__main__":
    test_files()
    test_exp62_primitives()
    test_new_policies()
    test_source()
    test_frame()
    print("EXP68 STATIC TESTS PASSED")
