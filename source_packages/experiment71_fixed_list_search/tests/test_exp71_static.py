"""Static tests of the Exp71 package. No Lean and no LeanDojo are needed.

The expected values of the shared primitives (text key, tactic head, candidate
order, the Wilson bound, and the children kept by sibling_text and
global_text) are those that experiment68_protocol.py of Exp68 and
experiment70_protocol.py of Exp70 give on the synthetic inputs below. If the
Exp70 package is next to this one, it is also compared directly.
Run: python3 tests/test_exp71_static.py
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

import experiment71_protocol as p  # noqa: E402
import experiment71_source as src  # noqa: E402

EXPECTED = {
    "choose_text": "51dcee53058b970e3620005c455c889a6d17201b0813f2a03e8b34b4b594a2db",
    "keys": "d585541a9876fa12560ea8a32a939481cfeacc0ce6059b0e3c77b4c313da49db",
    "heads": "08b23ecc9813c4d1412c3965875a905f116f32494e68c9e22c1de09d0b7605bd",
    "order": "cca8ec382a3d238f2b87ddb0a1bc4daac5e5793e3459fcceb1c1f1e57946f27e",
    "wilson": [0.040559499465846936, 0.1116202856268005, 0.10634435075531097],
}
# SHA-256 of frame/targets_pilot.jsonl and frame/targets_formal.jsonl, built with build_exp71_frame.py from the
# real Exp68 results archive (5377c290...) on 2026-11-20.
EXPECTED_FRAME = {
    "targets_pilot_sha256": "e5f80540a9d05f12181fd402fc51f0581753e44b8a8ffafa8168791d158b1723",
    "targets_formal_sha256": "562de147226949822d0aadef6fb04d3be53fc320888034d937eff92d8087583b",
}

TACTICS = ["simp", "simp_all", "aesop", "rfl", "norm_num", "ring_nf", "linarith", "omega", "decide",
           "simp only [foo]", "exact h", "intro x", "constructor", "ext x", "cases h", "induction n"]
GOAL_TEXTS = ["x : ℕ\n⊢ x + 0 = x", "  a   b : α\n\n h✝ : a = b\n⊢ b = a  ",
              "case h\nx✝¹ : ?m.123\n⊢ _uniq.45 = _let_match.7", "\r\nα : Type u_1\r\n⊢   True\r\n", ""]
PANEL = ["trivial", "simp_all", "simp only", "aesop", "rfl", "norm_num", "witness_a", "witness_b"]
HEAD_INPUTS = ["simp [a]", "  rw[h]", "exact (foo)", "{ simp }", "·simp", "a;b", "", "nlinarith [sq_nonneg (a - b)]"]
EXP68_PANEL = ["trivial", "simp_all", "simp only", "aesop (config := { maxRuleApplications := 16 })", "rfl",
               "ext <;> simp", "ring", "assumption", "simpa", "constructor", "solve_by_elim", "norm_num", "omega",
               "constructor <;> try assumption", "nlinarith", "ext", "simp", "exact False.elim", "intro h",
               "aesop (config := { maxRuleApplications := 32 })", "fun_prop", "positivity", "linarith", "intro",
               "ring_nf", "contradiction"]


def h(*parts: object) -> str:
    return hashlib.sha256("\0".join(map(str, parts)).encode()).hexdigest()


def sha(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def children_sets() -> list[tuple[str, str, list[dict]]]:
    """Synthetic children: text groups and structure groups that overlap only in part (as in Exp70)."""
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


def test_shared_primitives() -> None:
    sets = children_sets()
    selections = []
    for _, _, rows in sets:
        seen = {rows[0]["keys"]["text"]} if rows else set()
        selections.append({"sibling": indices(p.choose_children("sibling_text", rows)),
                           "global_empty": indices(p.choose_children("global_text", rows, set())),
                           "global_seen": indices(p.choose_children("global_text", rows, seen))})
    check(sha(selections) == EXPECTED["choose_text"],
          "sibling_text and global_text keep the children that Exp68 and Exp70 keep")
    check(sha([[p.normalize_goal_text(x), p.text_key(x)] for x in GOAL_TEXTS]) == EXPECTED["keys"],
          "text48_v1 text key as in Exp62, Exp68 and Exp70")
    check(sha([p.tactic_head(x) for x in HEAD_INPUTS]) == EXPECTED["heads"], "tactic head as in Exp68")
    check(sha([p.ordered_candidates(PANEL, w) for w in (None, "witness_a", "witness_b", "trivial", "absent")])
          == EXPECTED["order"], "witness at rank four as in Exp68")
    check([p.wilson_upper(0, 64), p.wilson_upper(3, 64), p.wilson_upper(5, 93)] == EXPECTED["wilson"],
          "one-sided Wilson bound as in Exp68")
    check(p.MAX_TACTIC_INVOCATIONS == 768 and p.MAX_EXPANDED_NODES == 32 and p.MAX_SEARCH_DEPTH == 6
          and p.POLICY_TIMEOUT_SECONDS == 240 and p.TACTIC_TIMEOUT_SECONDS == 30 and p.WITNESS_INSERT_INDEX == 3
          and p.COVERAGE_NONINFERIORITY_MARGIN == 0.05 and p.INFORMATION_FRACTION == (48, 64)
          and p.EFFICIENCY_PAIR_FRACTION == (60, 64) and p.REPO_COMMIT.startswith("29dcec07")
          and p.EXPECTED_ROOTS == {"pilot": 4, "formal": 93} and p.BOTH_CANONICALIZER == "exp70_both_v1"
          and p.STRUCTURE_KEY_PREFIX == "exp70-structure-v1:",
          "budgets, thresholds, commit, roots and key formats of Exp68 and Exp70")
    check(p.POLICY_ORDER_SEED == 710053 and p.BOOTSTRAP_SEED == 710055 and p.MAX_SESSION_RESTARTS == 12,
          "the seeds and the restart limit of Exp71")
    exp70_dir = p.MZX_ROOT / "experiment70_structure_key_search"
    if (exp70_dir / "experiment70_protocol.py").is_file():
        sys.path.insert(0, str(exp70_dir))
        p70 = importlib.import_module("experiment70_protocol")
        same = all(indices(p.choose_children(name, rows, {rows[0]["keys"][p.POLICY_KEY[name]]} if rows else set())
                           if name.startswith("global") else p.choose_children(name, rows))
                   == indices(p70.choose_children(name, rows, {rows[0]["keys"][p70.POLICY_KEY[name]]} if rows else set())
                              if name.startswith("global") else p70.choose_children(name, rows))
                   for _, _, rows in sets for name in p70.PRUNING_POLICIES)
        check(same and all(p.text_key(x) == p70.text_key(x) for x in GOAL_TEXTS)
              and p.both_key("a", "b") == p70.both_key("a", "b"),
              "the six policies of Exp70 and the keys agree with the Exp70 package next to this one")
    else:
        print("--  Exp70 package not next to this one; compared with the recorded values only")


def test_panel() -> None:
    reduced = p.reduced_panel(EXP68_PANEL, ["ext <;> simp", "exact False.elim"])
    check(reduced == [t for t in EXP68_PANEL if t not in p.REMOVED_GENERIC_TACTICS] and len(reduced) == 23,
          "the three near copies leave the panel, the order of the rest is kept")
    kept = p.reduced_panel(EXP68_PANEL, ["ring_nf", "exact False.elim"])
    check("ring_nf" in kept and len(kept) == 24, "a near copy that is an authored step stays")
    check(p.REMOVED_GENERIC_TACTICS == ("ring_nf", "aesop (config := { maxRuleApplications := 16 })",
                                       "constructor <;> try assumption"),
          "the removed tactics are those of the post hoc replay (Online Resource 1, S12.5)")


def test_policies() -> None:
    check(set(p.POLICY_KEY) == set(p.PRUNING_POLICIES) and set(p.POLICIES) == set(p.PRUNING_POLICIES) | {"full"}
          and len(p.POLICIES) == 7 and set(p.PRIMARY_POLICIES) == {"sibling_both", "global_both"}
          and p.WITNESS_KEY == p.ANCESTOR_KEY == "both",
          "seven policies; the decision is for sibling_both and global_both; witness and ancestors by both")
    divergent_differs = 0
    for _, _, rows in children_sets():
        kept = {name: indices(p.choose_children(name, rows)) for name in p.SIBLING_POLICIES}
        assert indices(p.choose_children("full", rows)) == list(range(len(rows)))
        for name in ("sibling_text", "sibling_both", "sibling_struct"):
            assert kept[name] == [int(g[0]["child_index"]) for g in p.key_groups(rows, p.POLICY_KEY[name])]
        # divergent: one member per text group; a member of other structure than the first whenever there is one
        groups = p.key_groups(rows, "text")
        div = kept["sibling_text_divergent"]
        assert len(div) == len(groups) == len(kept["sibling_text"]) and div == sorted(div)
        for group in groups:
            members = [int(r["child_index"]) for r in group]
            chosen = [i for i in div if i in members]
            assert len(chosen) == 1
            first_struct = group[0]["keys"]["struct"]
            others = [int(r["child_index"]) for r in group[1:] if r["keys"]["struct"] != first_struct]
            assert chosen[0] == (others[0] if others else members[0])
            divergent_differs += chosen[0] != members[0]
        for name in p.GLOBAL_POLICIES:
            kind = p.POLICY_KEY[name]
            assert p.choose_children(name, rows, set()) == p.choose_children(f"sibling_{kind}", rows)
    check(divergent_differs > 0, f"sibling_text_divergent keeps a member of other structure ({divergent_differs} "
                                 "groups in the synthetic nodes) and otherwise the first member")
    for name, arguments in (("global_text", ([],)), ("global_both", ([],)), ("head_dedup", ([],))):
        try:
            p.choose_children(name, *arguments)
            raise AssertionError(f"{name} must fail here")
        except ValueError:
            pass
    check(True, "a global policy needs the set of kept keys; unknown policies are refused")
    orders = {tuple(p.policy_order(f"t{i}")) for i in range(80)}
    check(all(sorted(o) == sorted(p.POLICIES) for o in orders) and len(orders) == len(p.POLICIES),
          "the policy order is one of the seven rotations")


class StubDojo:
    """The things of LeanDojo's Dojo that the layer overrides or reads."""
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

    def __enter__(self):
        return self, None

    def __exit__(self, *args):
        return False


def test_dojo_layer() -> None:
    import experiment71_dojo as layer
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
    for line in (json.dumps({"sid": 3}), json.dumps({"structKey": "other"}), "not json"):
        dojo.line = line
        dojo._read_next_line()
        assert layer.last_structure(dojo)["struct_key"] is None
    check(True, "a missing or malformed structure key is reported as unavailable")
    layer.check_lean_dojo_api({"BaseDojo": StubDojo})

    class Timeout(Exception):
        pass

    class State:
        pp = "⊢ True"

    class TimingOut(StubDojo):
        def run_tac(self, state, tactic):
            if tactic == "slow":
                raise Timeout()
            return State()

    api = {"Dojo": layer.make_dojo_class(TimingOut), "DojoTacticTimeoutError": Timeout, "ProofFinished": type("PF", (), {}),
           "TacticState": State, "LeanError": type("LE", (), {})}
    session = layer.Session(api, None, 30)

    def opened_state(self):
        return self, State()
    TimingOut.__enter__ = opened_state
    session.open()
    assert session.generation == 0 and session.run(State(), "fast")["kind"] == "tactic_state"
    assert session.run(State(), "slow")["kind"] == "tactic_timeout" and session.stale
    try:
        session.run(State(), "fast")
        raise AssertionError("a stale session must refuse a tactic")
    except RuntimeError:
        pass
    session.open()
    check(session.generation == 1 and not session.stale and session.run(State(), "fast")["kind"] == "tactic_state",
          "after a timeout the session refuses tactics until a fresh one is opened")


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
    ok = "foo.lean:1:0: warning: unused variable\n'foo' depends on axioms: [propext,\n Quot.sound]\n"
    check(src.lean_verdict(0, ok, "foo")["verified"] is True, "a clean compile is verified")
    for out in ("x.lean:4:2: error: unsolved goals\n'foo' depends on axioms: [propext]",
                "x.lean:4:0: warning: declaration uses 'sorry'\n'foo' depends on axioms: [sorryAx]", ""):
        check(src.lean_verdict(0, out, "foo")["verified"] is False, "not verified: error, sorry or no axioms line")
    import audit_exp71 as audit
    for tactics in (["simp"], ["ext x\n  simp", "exact h"], ["a\n\n   b  ", "c"]):
        assert audit.independent_render(tactics) == src.render_tactics(tactics)
    for out in (ok, "x.lean:4:2: error: e\n'foo' depends on axioms: [propext]", "'foo' depends on axioms: [propext,\n sorryAx]"):
        assert audit.independent_verdict(0, out, False) == src.lean_verdict(0, out, "foo")["verified"]
    check(True, "the audit renders and judges as the recompilation does")


def test_audit_primitives() -> None:
    import audit_exp71 as audit
    for witness in (None, "witness_a", "witness_b", "trivial", "simp only", "absent"):
        assert audit.own_candidate_order(PANEL, witness) == p.ordered_candidates(PANEL, witness)
    assert audit.own_both_key("t", "s") == p.both_key("t", "s")
    assert {name: rule[1] for name, rule in audit.RULES.items() if rule[1]} == p.POLICY_KEY
    assert {name for name, rule in audit.RULES.items() if rule[0] == "search"} == set(p.GLOBAL_POLICIES)
    assert tuple(audit.COMPARED) == tuple(p.KEY_COMPARISONS) and audit.NEAR_COPIES == p.REMOVED_GENERIC_TACTICS
    assert tuple(audit.PRIMARY) == tuple(p.PRIMARY_POLICIES)
    for authored in (["x"], ["ring_nf"], ["constructor <;> try assumption", "ring_nf"]):
        assert audit.own_panel(EXP68_PANEL, authored) == p.reduced_panel(EXP68_PANEL, authored)
    for _, _, rows in children_sets():
        children = [(r["tactic"], r["keys"]) for r in rows]
        for name in p.PRUNING_POLICIES:
            scope, kind, member = audit.RULES[name]
            seen = {r["keys"][kind] for r in rows[:2]} if scope == "search" else set()
            mine = audit.keep_indices(children, kind, member, scope, {k: None for k in seen})
            theirs = indices(p.choose_children(name, rows, seen if scope == "search" else None))
            assert mine == theirs, (name, mine, theirs)
    check(True, "the audit states the policies, the panel, the candidate order and the both key as the protocol does")


def test_frame() -> None:
    receipt = p.ARTIFACT_ROOT / "frame/receipt.json"
    if not receipt.is_file():
        print("--  frame not built yet; its SHA-256 is checked after build_exp71_frame.py")
        return
    value = p.read_json(receipt)
    for key, expected in EXPECTED_FRAME.items():
        path = p.ARTIFACT_ROOT / "frame" / key.replace("_sha256", ".jsonl")
        check(value[key] == expected and p.file_sha256(path) == expected, f"frame {key} is the recorded file")


if __name__ == "__main__":
    test_files()
    test_shared_primitives()
    test_panel()
    test_policies()
    test_dojo_layer()
    test_source()
    test_audit_primitives()
    test_frame()
    print("EXP71 STATIC TESTS PASSED")
