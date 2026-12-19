"""Static tests of the Exp70 package. No Lean and no LeanDojo are needed.

The expected values of the shared primitives (text key, tactic head, candidate
order, the Wilson bound, and the children kept by the two text policies) were
computed with experiment68_protocol.py of the Exp68 package on the synthetic
inputs below. If the Exp68 package is next to this one, it is also compared
directly.
Run: python3 tests/test_exp70_static.py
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

import experiment70_protocol as p  # noqa: E402
import experiment70_repl_patch as patch  # noqa: E402
import experiment70_source as src  # noqa: E402

EXPECTED = {
    "choose_text": "51dcee53058b970e3620005c455c889a6d17201b0813f2a03e8b34b4b594a2db",
    "keys": "d585541a9876fa12560ea8a32a939481cfeacc0ce6059b0e3c77b4c313da49db",
    "heads": "08b23ecc9813c4d1412c3965875a905f116f32494e68c9e22c1de09d0b7605bd",
    "order": "cca8ec382a3d238f2b87ddb0a1bc4daac5e5793e3459fcceb1c1f1e57946f27e",
    "wilson": [0.040559499465846936, 0.1116202856268005, 0.10634435075531097],
}
# The frozen targets of Exp68 (SHA-256 of pilot/frozen/targets.jsonl and formal/frozen/targets.jsonl
# in the Exp68 results archive); the frame of Exp70 is a byte copy of them.
EXPECTED_FRAME = {
    "targets_pilot_sha256": "76239f52a8d6d22581ee3cc658d03fa6a0f3b58aa267949be68f04aecf1fae2b",
    "targets_formal_sha256": "fbdb9494c8bb2a6f4a2ce556b1033577ee1904223b0593eac313361e9f3c57e1",
}

TACTICS = ["simp", "simp_all", "aesop", "rfl", "norm_num", "ring_nf", "linarith", "omega", "decide",
           "simp only [foo]", "exact h", "intro x", "constructor", "ext x", "cases h", "induction n"]
GOAL_TEXTS = ["x : ℕ\n⊢ x + 0 = x", "  a   b : α\n\n h✝ : a = b\n⊢ b = a  ",
              "case h\nx✝¹ : ?m.123\n⊢ _uniq.45 = _let_match.7", "\r\nα : Type u_1\r\n⊢   True\r\n", ""]
PANEL = ["trivial", "simp_all", "simp only", "aesop", "rfl", "norm_num", "witness_a", "witness_b"]
HEAD_INPUTS = ["simp [a]", "  rw[h]", "exact (foo)", "{ simp }", "·simp", "a;b", "", "nlinarith [sq_nonneg (a - b)]"]


def h(*parts: object) -> str:
    return hashlib.sha256("\0".join(map(str, parts)).encode()).hexdigest()


def sha(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def children_sets() -> list[tuple[str, str, list[dict]]]:
    """Synthetic children: text groups and structure groups that overlap only in part."""
    out = []
    for case in range(40):
        n = case % 13
        rows = []
        for i in range(n):
            tactic = TACTICS[(case * 7 + i * 3) % len(TACTICS)] + ("" if i % 3 else f" -- {case}")
            text = h("text", case, (i * (case % 4 + 1)) % max(1, n // 2 + 1))
            struct = h("struct", case, (i * (case % 3 + 1)) % max(1, n // 3 + 2))
            rows.append({"child_index": i, "tactic": tactic, "head": tactic.split()[0],
                         "keys": p.child_keys(text, struct), "endpoint_key": text,
                         "state_text_sha256": h("state", case, i % 3)})
        out.append((f"target{case % 5}", h("node", case), rows))
    return out


def indices(rows: list) -> list[int]:
    return [int(r["child_index"]) for r in rows]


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
    manifest = PACKAGE / "PACKAGE_MANIFEST.json"
    if manifest.is_file():
        rows = json.loads(manifest.read_text(encoding="utf-8"))["files"]
        check({r["path"] for r in rows} == set(p.PACKAGE_FILES)
              and all(p.file_sha256(PACKAGE / r["path"]) == r["sha256"] for r in rows),
              "every package file has the SHA-256 of the manifest")


def test_exp68_primitives() -> None:
    sets = children_sets()
    selections = []
    for _, _, rows in sets:
        seen = {rows[0]["keys"]["text"]} if rows else set()
        selections.append({"sibling": indices(p.choose_children("sibling_text", rows)),
                           "global_empty": indices(p.choose_children("global_text", rows, set())),
                           "global_seen": indices(p.choose_children("global_text", rows, seen))})
    check(sha(selections) == EXPECTED["choose_text"],
          "sibling_text and global_text keep the children that effect_aware and global_merge of Exp68 keep")
    check(sha([[p.normalize_goal_text(x), p.text_key(x)] for x in GOAL_TEXTS]) == EXPECTED["keys"],
          "text48_v1 text key as in Exp62 and Exp68")
    check(sha([p.tactic_head(x) for x in HEAD_INPUTS]) == EXPECTED["heads"], "tactic head as in Exp68")
    check(sha([p.ordered_candidates(PANEL, w) for w in (None, "witness_a", "witness_b", "trivial", "absent")])
          == EXPECTED["order"], "witness at rank four as in Exp68")
    check([p.wilson_upper(0, 64), p.wilson_upper(3, 64), p.wilson_upper(5, 93)] == EXPECTED["wilson"],
          "one-sided Wilson bound as in Exp68")
    check(p.MAX_TACTIC_INVOCATIONS == 768 and p.MAX_EXPANDED_NODES == 32 and p.MAX_SEARCH_DEPTH == 6
          and p.POLICY_TIMEOUT_SECONDS == 240 and p.TACTIC_TIMEOUT_SECONDS == 30 and p.WITNESS_INSERT_INDEX == 3
          and p.COVERAGE_NONINFERIORITY_MARGIN == 0.05 and p.INFORMATION_FRACTION == (48, 64)
          and p.EFFICIENCY_PAIR_FRACTION == (60, 64) and p.REPO_COMMIT.startswith("29dcec07")
          and p.EXPECTED_ROOTS == {"pilot": 4, "formal": 93},
          "budgets, thresholds, commit and number of roots of Exp68")
    exp68_dir = p.MZX_ROOT / "experiment68_search_policies"
    if (exp68_dir / "experiment68_protocol.py").is_file():
        sys.path.insert(0, str(exp68_dir))
        p68 = importlib.import_module("experiment68_protocol")
        same = True
        for target, node, rows in sets:
            seen = {rows[0]["keys"]["text"]} if rows else set()
            same = same and indices(p.choose_children("sibling_text", rows)) == indices(
                p68.choose_children("effect_aware", rows, target, node))
            same = same and indices(p.choose_children("global_text", rows, seen)) == indices(
                p68.choose_children("global_merge", rows, target, node, seen))
        check(same and all(p.text_key(x) == p68.endpoint_key(x) for x in GOAL_TEXTS)
              and all(p.ordered_candidates(PANEL, w) == p68.ordered_candidates(PANEL, w)
                      for w in (None, "witness_a", "trivial")),
              "direct comparison with the Exp68 package next to this one")
    else:
        print("--  Exp68 package not next to this one; compared with the recorded values only")


def test_keys_and_policies() -> None:
    check(p.both_key("a", "b") == p.both_key("a", "b") and len({p.both_key("a", "b"), p.both_key("a", "c"),
                                                                 p.both_key("c", "b"), p.both_key("b", "a")}) == 4,
          "the both key is equal exactly when text and structure are equal")
    check(set(p.POLICY_KEY) == set(p.PRUNING_POLICIES) and set(p.POLICIES) == set(p.PRUNING_POLICIES) | {"full"}
          and set(p.PRIMARY_POLICIES) == {"sibling_both", "global_both"}
          and p.EXP68_POLICY == {"full": "full", "sibling_text": "effect_aware", "global_text": "global_merge"},
          "six policies; the decision is for sibling_both and global_both")
    split_text = split_struct = 0
    for _, _, rows in children_sets():
        kept = {name: indices(p.choose_children(name, rows)) for name in p.SIBLING_POLICIES}
        pairs = {(r["keys"]["text"], r["keys"]["struct"]) for r in rows}
        assert indices(p.choose_children("full", rows)) == list(range(len(rows)))
        assert len(kept["sibling_both"]) == len(pairs) == len(p.key_groups(rows, "both"))
        assert set(kept["sibling_text"]) <= set(kept["sibling_both"]) >= set(kept["sibling_struct"])
        for name in p.SIBLING_POLICIES:
            kind = p.POLICY_KEY[name]
            assert kept[name] == [int(g[0]["child_index"]) for g in p.key_groups(rows, kind)]
            assert kept[name] == sorted(kept[name])
        for name in p.GLOBAL_POLICIES:
            kind = p.POLICY_KEY[name]
            assert p.choose_children(name, rows, set()) == p.choose_children(f"sibling_{kind}", rows)
            seen = {r["keys"][kind] for r in rows[:2]}
            got = p.choose_children(name, rows, seen)
            assert [r["keys"][kind] for r in got] == [r["keys"][kind] for r in p.choose_children(
                f"sibling_{kind}", rows) if r["keys"][kind] not in seen]
            assert seen == {r["keys"][kind] for r in rows[:2]}, "the set of kept keys must not be changed"
        by_text: dict[str, set[str]] = {}
        by_struct: dict[str, set[str]] = {}
        for r in rows:
            by_text.setdefault(r["keys"]["text"], set()).add(r["keys"]["struct"])
            by_struct.setdefault(r["keys"]["struct"], set()).add(r["keys"]["text"])
        assert p.split_groups(rows, "text", "struct") == sum(len(v) > 1 for v in by_text.values())
        assert p.split_groups(rows, "struct", "text") == sum(len(v) > 1 for v in by_struct.values())
        split_text += p.split_groups(rows, "text", "struct")
        split_struct += p.split_groups(rows, "struct", "text")
    check(split_text > 0 and split_struct > 0,
          f"sibling policies keep the first child of each key ({split_text} text groups split by structure, "
          f"{split_struct} structure groups split by text in the synthetic nodes)")
    for name, arguments in (("global_text", ([],)), ("global_both", ([],)), ("head_dedup", ([],))):
        try:
            p.choose_children(name, *arguments)
            raise AssertionError(f"{name} must fail here")
        except ValueError:
            pass
    check(True, "a global policy needs the set of kept keys; unknown policies are refused")
    orders = {tuple(p.policy_order(f"t{i}")) for i in range(60)}
    check(all(sorted(o) == sorted(p.POLICIES) for o in orders) and len(orders) == len(p.POLICIES),
          "the policy order is one of the six rotations")


REPL_SKETCH = '''import Lean.Elab.Frontend
namespace LeanDojo
end LeanDojo
'''


def test_repl_patch() -> None:
    try:
        patch.patch_repl(REPL_SKETCH)
        raise AssertionError("a file that is not LeanDojo's REPL must be refused")
    except patch.ReplPatchError as error:
        check("LeanDojo.loop" in str(error), "the patch refuses a file without the expected lines")
    check(all(new.count("\n") >= old.count("\n") for old, new, _ in patch.REPLACEMENTS)
          and not any(word in new for _, new, _ in patch.REPLACEMENTS for word in patch.FORBIDDEN_AFTER),
          "every replacement keeps or adds lines and leaves no original name")
    original = p.MATHLIB_REPO / "Lean4Repl.lean"
    if original.is_file():
        text = original.read_text(encoding="utf-8")
        patched = patch.patch_repl(text)
        lines = patch.changed_lines(text, patched)
        check("exp70_repl" in patched and "import Exp70Structure" in patched,
              f"the patch applies to Lean4Repl.lean of the traced checkout ({lines['removed']} lines removed, "
              f"{lines['added']} added; reference file: {patch.sha256_text(text) == patch.REFERENCE_REPL_SHA256})")
    else:
        print(f"--  {original} not found; the patch is tried by build_exp70_repl.py")


class StubDojo:
    """The three things of LeanDojo's Dojo that the Exp70 layer overrides or reads."""
    code = "import Lean4Repl\nimport Exp70Repl\n\ntheorem t : True := by\n  lean_dojo_repl\n  sorry\n"
    line = "{}"

    def __init__(self, entry=None, timeout=600, additional_imports=[]):
        pass

    def _get_modified_proof(self, traced_file):
        return self.code

    def _read_next_line(self):
        return self.line, "messages"

    def run_tac(self, state, tactic):
        raise NotImplementedError


def test_dojo_layer() -> None:
    import experiment70_dojo as layer
    cls = layer.make_dojo_class(StubDojo)
    dojo = cls()
    check(dojo._get_modified_proof(None) == StubDojo.code.replace("lean_dojo_repl", "exp70_repl"),
          "only the REPL tactic of the modified file is replaced")
    for code, label in ((StubDojo.code.replace("import Exp70Repl\n", ""), "the import is missing"),
                        (StubDojo.code + "-- lean_dojo_repl\n", "the tactic name occurs twice"),
                        (StubDojo.code.replace("lean_dojo_repl", "skip"), "the tactic is missing")):
        broken = cls()
        broken.code = code
        try:
            broken._get_modified_proof(None)
            raise AssertionError(label)
        except ValueError:
            pass
    check(True, "a modified file without exactly one REPL tactic and the import is refused")
    key = p.STRUCTURE_KEY_PREFIX + "0123456789abcdef0123456789abcdef"
    dojo.line = json.dumps({"sid": 3, "tacticState": "⊢ True", "error": None, "structKey": key, "structVisited": 17})
    check(dojo._read_next_line() == (dojo.line, "messages") and layer.last_structure(dojo) == {
        "struct_key": key, "struct_visited": 17, "struct_error_sha256": None, "struct_error_tail": None},
        "the structure key is read from the line LeanDojo parsed, which is returned unchanged")
    for line, label in ((json.dumps({"sid": 3, "tacticState": "⊢ True", "error": None}), "no key"),
                        (json.dumps({"structKey": "something else"}), "a key of another form"),
                        (json.dumps({"structKey": None, "structError": "boom"}), "an error"),
                        ("not json", "a line that is not JSON")):
        dojo.line = line
        dojo._read_next_line()
        assert layer.last_structure(dojo)["struct_key"] is None, label
    assert layer.last_structure(dojo)["struct_error_sha256"] is None
    dojo.line = json.dumps({"structKey": None, "structError": "boom"})
    dojo._read_next_line()
    check(layer.last_structure(dojo)["struct_error_tail"] == "boom",
          "a missing or malformed structure key is reported as unavailable, with the error if there is one")
    layer.check_lean_dojo_api({"BaseDojo": StubDojo})

    class OldDojo:
        def __init__(self, entry, timeout=600):
            pass

        def run_tac(self, state, tactic):
            pass

    try:
        layer.check_lean_dojo_api({"BaseDojo": OldDojo})
        raise AssertionError("a LeanDojo without the needed methods must be refused")
    except ValueError as error:
        check("additional_imports" in str(error) and "_read_next_line" in str(error),
              "a LeanDojo without the methods the layer needs is refused at the freeze")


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
    import audit_exp70 as audit
    for tactics in (["simp"], ["ext x\n  simp", "exact h"], ["a\n\n   b  ", "c"]):
        assert audit.independent_render(tactics) == src.render_tactics(tactics)
    for out in (ok, "x.lean:4:2: error: e\n'foo' depends on axioms: [propext]", "'foo' depends on axioms: [propext,\n sorryAx]"):
        assert audit.independent_verdict(0, out, False) == src.lean_verdict(0, out, "foo")["verified"]
    check(True, "the audit renders and judges as the recompilation does")


def test_audit_primitives() -> None:
    import audit_exp70 as audit
    for witness in (None, "witness_a", "witness_b", "trivial", "simp only", "absent"):
        assert audit.own_candidate_order(PANEL, witness) == p.ordered_candidates(PANEL, witness)
    assert audit.own_candidate_order(["a", "b"], "b") == p.ordered_candidates(["a", "b"], "b") == ["a", "b"]
    assert audit.own_both_key("t", "s") == p.both_key("t", "s")
    assert {name: rule[1] for name, rule in audit.RULES.items() if rule[1]} == p.POLICY_KEY
    assert {name for name, rule in audit.RULES.items() if rule[0] == "search"} == set(p.GLOBAL_POLICIES)
    assert audit.REPEATS_EXP68 == p.EXP68_POLICY and tuple(audit.COMPARED) == tuple(p.KEY_COMPARISONS)
    check(True, "the audit states the policies, the candidate order and the both key as the protocol does")


def test_frame() -> None:
    receipt = p.ARTIFACT_ROOT / "frame/receipt.json"
    if not receipt.is_file():
        print("--  frame not built yet; its SHA-256 is checked after build_exp70_frame.py")
        return
    value = p.read_json(receipt)
    for key, expected in EXPECTED_FRAME.items():
        check(value[key] == expected and p.file_sha256(p.ARTIFACT_ROOT / "frame" / key.replace("_sha256", ".jsonl")) == expected,
              f"frame {key} is the Exp68 file")


if __name__ == "__main__":
    test_files()
    test_exp68_primitives()
    test_keys_and_policies()
    test_repl_patch()
    test_dojo_layer()
    test_source()
    test_audit_primitives()
    test_frame()
    print("EXP70 STATIC TESTS PASSED")
