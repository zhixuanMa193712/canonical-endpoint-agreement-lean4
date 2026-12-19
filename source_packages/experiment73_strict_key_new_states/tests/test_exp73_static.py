"""Static tests of the Exp73 package; no Lean, no GPU. Run: python3 tests/test_exp73_static.py

The expected textual keys of Exp65 to Exp69 were computed with experiment67_protocol.py (they are
those of the Exp69 static test); key_text69 must reproduce them.
"""
from __future__ import annotations

import json
import py_compile
import sys
import tempfile
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGE))

import experiment73_protocol as p  # noqa: E402

EXPECTED_KEYS_69 = {
    "x : ℕ\n⊢ x + 0 = x": "dacae47e3c6db79ea82c3bb9964e12d8daa69ff608d91ea532b7976633ec52b8",
    "  a   b : α\n\n h✝ : a = b\n⊢ b = a  ": "4bf94aa6c94ce235233365ef0476cbf5ba54562425c2727bdee57e97726e1b01",
    "case h\nx✝¹ : ?m.123\n⊢ _uniq.45 = _let_match.7": "74508f0bbe7a9bfa3f3c047f10bd1c8387caa724a66445fa367448f8a5c534c1",
}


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


def test_worker() -> None:
    check(p.file_sha256(PACKAGE / p.LEAN_FILE_NAME) == p.LEAN_WORKER_SHA256,
          "the Lean program is the Exp69 continuation worker, version 2, unchanged")
    check(p.v2_prefix_sha256() == p.V2_PREFIX_SHA256, "it starts with the Exp65 measurement program, version 2")
    exp69_cases = json.loads((PACKAGE / "tests/continuation_cases_expected.json").read_text(encoding="utf-8"))
    check(set(exp69_cases) == {"names", "instances", "goals", "data", "order"}, "the Exp69 Lean test cases are kept")


def test_keys() -> None:
    for raw, expected in EXPECTED_KEYS_69.items():
        check(p.endpoint_keys(raw, "S", "N", 1)["key_text69"] == expected, f"key_text69 as in Exp67 and Exp69: {raw[:12]!r}")
    n = p.normalize_text
    check(n("h : _fvar.479458 = _fvar.479474") == n("h : _fvar.12 = _fvar.13") != n("h : _fvar.12 = _fvar.12"),
          "internal names are renumbered by first occurrence, and their pattern is kept")
    check(n("?u.7 ?m.7 _uniq.7 _proof_7 _auxLemma.7 x✝³ y✝") == "?u.#1 ?m.#1 _uniq.#1 _proof_#1 _auxLemma.#1 x✝#1 y✝#2",
          "one sequence per kind of internal name")
    check(n("a✝¹ b✝ a✝¹") == n("a✝² b✝⁵ a✝²") != n("a✝¹ b✝¹ a✝¹"), "hygiene superscripts keep their pattern")
    check(n("  x  :   ℕ\n\n⊢ x\t+ 0 = x ") == "x : ℕ\n⊢ x + 0 = x", "white space is handled as before")
    check(n("foo.match_1 bar_proof_x") == "foo.match_1 bar_proof_x", "ordinary names are left alone")
    k1 = p.endpoint_keys("h : _fvar.1", "S", None, 1)
    k2 = p.endpoint_keys("h : _fvar.2", "S", None, 1)
    k3 = p.endpoint_keys("h : _fvar.2", "T", None, 1)
    check(k1["key_text"] == k2["key_text"] and k1["key_text69"] != k2["key_text69"] and k1["key_strict"] == k2["key_strict"],
          "numbering alone separates the old textual key, not the corrected one")
    check(k2["key_strict"] != k3["key_strict"] and p.pair_class(k2, k3) == "text_only", "structure separates the strict key")
    check(p.pair_class(k1, k2) == "strict", "a strict pair")
    check(p.pair_class(p.endpoint_keys("a", "S", None, 1), p.endpoint_keys("b", "S", None, 1)) == "struct_only",
          "a structural pair")


def test_rules() -> None:
    check(p.compose(["simp"]) == "simp" and p.compose(["intro x -- c", "exact x"]) == "((intro x -- c\n); (exact x\n))",
          "a composed step closes every part on a new line")
    samples = [{"text": t} for t in ("simp", "  ring  ", "simp [h]", "#eval 1", "", "simp  [h]", "nlinarith [sq_nonneg x]")]
    cands = p.root_candidates(samples)
    check([c["tactic"] for c in cands[:23]] == list(p.PROGRAMS) and [c["tactic"] for c in cands[23:]]
          == ["simp [h]", "nlinarith [sq_nonneg x]"], "candidates: the 23 programs, then the new distinct samples")
    check(cands[p.PROGRAMS.index("simp")]["sources"] == ["panel", "bfs"], "a program the model also sampled is marked")
    check(p.root_sub_batches(900) == [32, 32] and p.root_sub_batches(1500) == [16] * 4 and p.root_sub_batches(3000) == [8] * 8,
          "64 samples per root in the sub-batches of Exp67")
    check(p.anchor_sub_batches(2048) == [16] and p.anchor_sub_batches(2049) == [8, 8], "16 samples per anchor as in Exp69")
    check(p.selection_key(630002, "abc") == __import__("hashlib").sha256(b"630002\x00abc").hexdigest(),
          "the selection key of Exp63")
    up0 = p.wilson_upper_one_sided(0, 300)
    check(abs(up0 - 2.7055 / (300 + 2.7055)) < 1e-4 and up0 <= p.FAIL_SHARE_MAX, "0 of 300 states passes the 1% bound")
    check(p.wilson_upper_one_sided(1, 300) > p.FAIL_SHARE_MAX, "1 of 300 states does not")
    check(p.PAIRS_PER_ROOT == {"strict": 8, "text_only": 4, "struct_only": 4} and p.TWOSTEP_ITEMS == 300
          and p.PUSH_ITEMS == 300, "the caps of the design")
    check(p.GENERATION_SPEC["files_sha256"] == "995a6f8929f07a68e8a4c22660d1107bb28b2b9c3ccd3d3c74b7b47564a1336a",
          "the BFS-Prover-V2 files of Exp67 and Exp69")


def test_fake_lean() -> None:
    sys.path.insert(0, str(PACKAGE / "tests/fake_pipeline"))
    import fakesem
    start = fakesem.root_state("x", 100)
    s1, e1 = fakesem.run(start, p.compose(["simp", "intro x"]))
    s2, _ = fakesem.run(fakesem.run(start, "simp")[0], "intro x")
    check(e1 is None and s1 == s2, "the fake runs a composed step as its parts one after the other")


if __name__ == "__main__":
    test_files()
    test_worker()
    test_keys()
    test_rules()
    test_fake_lean()
    print("EXP73 STATIC TESTS PASSED")
