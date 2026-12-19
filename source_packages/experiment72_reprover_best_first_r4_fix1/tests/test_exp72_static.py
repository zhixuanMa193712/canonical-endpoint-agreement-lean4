"""Static tests of the Exp72 package. No Lean, no LeanDojo and no GPU are needed.

Correction fix1: the package files are those of fix1, the lock check of fix1
refuses a root frozen with other execution code or with another analysis, and
the rule for failures before the policies differ is the one written on
2026-11-23.
Run: python3 tests/test_exp72_static.py
"""
from __future__ import annotations

import hashlib
import json
import py_compile
import sys
import tempfile
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGE))

import experiment72_fix1 as fx  # noqa: E402
import experiment72_protocol as p  # noqa: E402
import experiment72_source as src  # noqa: E402

GOAL_TEXTS = ["x : ℕ\n⊢ x + 0 = x", "  a   b : α\n\n h✝ : a = b\n⊢ b = a  ",
              "case h\nx✝¹ : ?m.123\n⊢ _uniq.45 = _let_match.7", "\r\nα : Type u_1\r\n⊢   True\r\n", ""]
EXPECTED = {
    # the text48_v1 keys of Exp62 to Exp71 on GOAL_TEXTS (as in the Exp70 and Exp71 static tests)
    "keys": "d585541a9876fa12560ea8a32a939481cfeacc0ce6059b0e3c77b4c313da49db",
    "one_text_key": "d07297ec6fbedac56874bd789f826542e3b05a0af4a0e28ccafc0707c6a63414",
    # the both key of Exp70 and Exp71 for ("a", "b")
    "both_ab": "61b386d386fb83c07994194629b4852bcc247a4814fbb6b88e514b7e064acf75",
}


def sha(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def check(condition: bool, label: str) -> None:
    if not condition:
        raise AssertionError(label)
    print(f"ok  {label}")


def test_files() -> None:
    for name in fx.FIX1_PACKAGE_FILES:
        path = PACKAGE / name
        check(path.is_file(), f"package file present: {name}")
        if name.endswith(".py"):
            with tempfile.TemporaryDirectory() as tmp:
                py_compile.compile(str(path), cfile=str(Path(tmp) / "x.pyc"), doraise=True)
    listed = set(fx.FIX1_PACKAGE_FILES) | {"PACKAGE_MANIFEST.json"}
    present = {str(x.relative_to(PACKAGE)) for x in PACKAGE.rglob("*") if x.is_file()
               and "__pycache__" not in x.parts and x.suffix != ".pyc"}
    check(present <= listed, f"no unlisted file in the package: {sorted(present - listed)}")
    manifest = PACKAGE / "PACKAGE_MANIFEST.json"
    if manifest.is_file():
        rows = json.loads(manifest.read_text(encoding="utf-8"))["files"]
        check({r["path"] for r in rows} == set(fx.FIX1_PACKAGE_FILES)
              and all(p.file_sha256(PACKAGE / r["path"]) == r["sha256"] for r in rows),
              "every package file has the SHA-256 of the manifest")


def test_fix1_locks() -> None:
    execution = ("experiment72_policy_worker.py", "run_exp72.py", "experiment72_dojo.py", "recompile_exp72.py",
                 "experiment72_protocol.py", "freeze_exp72.py", "experiment72_generator_server.py")
    check(set(fx.CHANGED_FILES) <= set(p.PACKAGE_FILES) and not set(execution) & set(fx.CHANGED_FILES),
          "fix1 changes only the analysis, the audit, the export, the tests and the README")
    check(all(fx.CHANGED_FILES[n] != p.file_sha256(PACKAGE / n) for n in fx.CHANGED_FILES),
          "every changed file differs from its r4 version")
    first = p.implementation_locks()
    for lock in first:
        if lock["path"] in fx.CHANGED_FILES:
            lock["sha256"] = fx.CHANGED_FILES[lock["path"]]
    fx.check_frozen_locks({"implementation_locks": first})
    check(True, "a design frozen with the r4 package passes the fix1 lock check")
    for name, label in (("experiment72_policy_worker.py", "other execution code"),
                        ("audit_exp72.py", "another audit than the r4 one")):
        bad = [dict(lock, sha256="0" * 64) if lock["path"] == name else lock for lock in first]
        try:
            fx.check_frozen_locks({"implementation_locks": bad})
            raise AssertionError(label)
        except ValueError:
            check(True, f"the fix1 lock check refuses a design frozen with {label}")


def test_before_divergence() -> None:
    import analyze_exp72 as an
    def row(calls, expansions, failed=(True, True, True)):
        r = {}
        for policy, c, e, f in zip(p.POLICIES, calls, expansions, failed):
            r.update({f"{policy}_operational_failure": f, f"{policy}_tactic_invocations": c, f"{policy}_expansions": e})
        return r
    check(an.before_divergence(row((0, 0, 0), (0, 0, 0))) and an.before_divergence(row((50, 50, 50), (1, 1, 1))),
          "failures before any search or at one call of the first expansion are before divergence")
    check(not an.before_divergence(row((522, 266, 266), (9, 5, 5))) and not an.before_divergence(
        row((979, 979, 979), (14, 14, 14))) and not an.before_divergence(
        row((1024, 979, 979), (15, 14, 14), (False, True, True))) and not an.before_divergence(
        row((50, 50, 51), (1, 1, 1))),
          "a failure later, at different calls, or in some policies only, is not")


def test_keys_and_constants() -> None:
    check(sha([[p.normalize_goal_text(x), p.text_key(x)] for x in GOAL_TEXTS]) == EXPECTED["keys"]
          and p.text_key(GOAL_TEXTS[0]) == EXPECTED["one_text_key"], "text48_v1 text key as in Exp62 to Exp71")
    check(p.both_key("a", "b") == EXPECTED["both_ab"], "both key as in Exp70 and Exp71")
    check(p.GENERATOR["num_beams"] == p.GENERATOR["num_return_sequences"] == 64 and p.GENERATOR["do_sample"] is False
          and p.GENERATOR["max_input_tokens"] == 2300 and p.GENERATOR["max_new_tokens"] == 512
          and p.GENERATOR["length_penalty"] == 0.0
          and p.GENERATOR["files_sha256"] == "b1f743af55edf2655c9d345c413b5efa0d8f86e5d9dbbc0607788d0847d430d2",
          "beam search with 64 beams on the model files of Exp67")
    check(p.MAX_TACTIC_INVOCATIONS == 1024 and p.POLICY_TIMEOUT_SECONDS == 600 and p.TACTIC_TIMEOUT_SECONDS == 30
          and p.ROOTS == {"pilot": 8, "formal": 640} and p.INFORMATION_MINIMUM_MULTISTEP_SOLVES == 60
          and p.COVERAGE_NONINFERIORITY_MARGIN == 0.05 and p.EFFICIENCY_PAIR_FRACTION == (60, 64)
          and p.SAMPLE_SEED == 720061 and p.POLICY_ORDER_SEED == 720053 and p.BOOTSTRAP_SEED == 720055,
          "budgets, roots, thresholds and seeds of the design")
    check(p.POLICIES == ("none", "text", "both") and p.POLICY_KEY == {"text": "text", "both": "both"}
          and p.PRIMARY_POLICY == "both", "three policies; the decision is for both against none")
    orders = {tuple(p.policy_order(f"t{i}")) for i in range(60)}
    check(all(sorted(o) == sorted(p.POLICIES) for o in orders) and len(orders) == 3,
          "the policy order is one of the three rotations")


def test_proposals() -> None:
    texts = ["simp", " simp ", "<a>rw [foo]</a>", "rw [foo]", "sorry", "exact h", "", "linarith"]
    scores = [-0.1, -0.2, -0.3, -0.4, -0.5, -0.6, -0.7, -0.8]
    tactics, kept = p.distinct_proposals(texts, scores)
    check(tactics == ["simp", "rw [foo]", "sorry", "exact h", "linarith"] and kept == [-0.1, -0.3, -0.5, -0.6, -0.8],
          "proposals are cleaned of marks and white space and a repeated tactic keeps its first score")
    for tactic, expected in (("sorry", True), ("exact sorry", True), ("admit", True), ("simp [sorry_lemma]", False),
                             ("run_tac foo", True), ("#eval 1", True), ("simp", False), ("", True)):
        assert p.blocked(tactic) is expected, tactic
    check(True, "sorry, admit and code that leaves Lean are blocked; a name that only contains sorry is not")
    import audit_exp72 as audit
    for tactic in ("sorry", "exact sorry", "admit", "simp [sorry_lemma]", "run_tac foo", "#eval 1", "simp", "",
                   "IO.FS.readFile", "unsafe_thing"):
        assert audit.own_blocked(tactic) == p.blocked(tactic), tactic
    assert audit.own_both_key("t", "s") == p.both_key("t", "s")
    assert {k: v for k, v in audit.MERGE_KEY.items() if v} == p.POLICY_KEY and set(audit.MERGE_KEY) == set(p.POLICIES)
    check(True, "the audit blocks, keys and merges as the protocol does")


def test_proposal_cache() -> None:
    import experiment72_generator_client as gc

    class Stub:
        calls = 0

        def request(self, message):
            Stub.calls += 1
            return {"texts": ["simp", "simp", "rfl"], "scores": [-1.0, -1.5, -2.0], "input_tokens": 3,
                    "truncated": False, "seconds": 0.01}

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        first, generated = gc.proposals_for(root, "pilot", "t1", "k1", "⊢ True", Stub(), "r" * 64)
        again, generated_again = gc.proposals_for(root, "pilot", "t1", "k1", "⊢ other text", None, "r" * 64)
        check(generated and not generated_again and first == again and Stub.calls == 1
              and first["tactics"] == ["simp", "rfl"] and first["input_text"] == "⊢ True",
              "a text key is generated once; later searches read the same sealed file")
        try:
            gc.proposals_for(root, "pilot", "t1", "k2", "⊢ True", None, "r" * 64)
            raise AssertionError("a missing proposal without a generator must fail")
        except gc.GeneratorError:
            check(True, "a missing proposal without a generator is an error, not an empty list")


class StubDojo:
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
    import experiment72_dojo as layer
    cls = layer.make_dojo_class(StubDojo)
    check(cls()._get_modified_proof(None) == StubDojo.code.replace("lean_dojo_repl", "exp70_repl"),
          "only the REPL tactic of the modified file is replaced")
    layer.check_lean_dojo_api({"BaseDojo": StubDojo})

    class Timeout(Exception):
        pass

    class State:
        pp = "⊢ True"

    class GivenUp:
        pass

    class Answering(StubDojo):
        def run_tac(self, state, tactic):
            if tactic == "slow":
                raise Timeout()
            if tactic == "sorry":
                return GivenUp()
            return State()

        def __enter__(self):
            return self, State()

    api = {"Dojo": layer.make_dojo_class(Answering), "DojoTacticTimeoutError": Timeout,
           "ProofFinished": type("PF", (), {}), "TacticState": State, "LeanError": type("LE", (), {}),
           "ProofGivenUp": GivenUp}
    session = layer.Session(api, None, 30)
    session.open()
    assert session.run(State(), "sorry")["kind"] == "proof_given_up"
    assert session.run(State(), "slow")["kind"] == "tactic_timeout" and session.stale
    try:
        session.run(State(), "fast")
        raise AssertionError("a stale session must refuse a tactic")
    except RuntimeError:
        pass
    session.open()
    check(session.generation == 1 and session.run(State(), "fast")["kind"] == "tactic_state",
          "a proof given up is a rejection; after a timeout a fresh session is needed")


SOURCE = '''import Mathlib.Data.Nat.Basic

theorem foo (n : ℕ) : n + 0 = n := by
  simp

def f : ℕ := 3
'''


def test_source() -> None:
    new = src.replace_proof(SOURCE, (3, 1), (4, 7), ["rw [Nat.add_zero]"], "foo")
    check(new.endswith("def f : ℕ := 3\n\n#print axioms foo\n") and ":= by\n  rw [Nat.add_zero]\n" in new,
          "a found proof replaces the proof in its source file")
    import audit_exp72 as audit
    for tactics in (["simp"], ["ext x\n  simp", "exact h"]):
        assert audit.independent_render(tactics) == src.render_tactics(tactics)
    check(True, "the audit renders as the recompilation does")


if __name__ == "__main__":
    test_files()
    test_fix1_locks()
    test_before_divergence()
    test_keys_and_constants()
    test_proposals()
    test_proposal_cache()
    test_dojo_layer()
    test_source()
    print("EXP72 FIX1 STATIC TESTS PASSED")
