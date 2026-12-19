"""Static tests of the Exp69 package; no Lean, no GPU. Run: python3 tests/test_exp69_static.py

The expected values of the keys were computed with experiment67_protocol.py (the canonicalizers
of Exp65 to Exp67) on the inputs below.
"""
from __future__ import annotations

import py_compile
import sys
import tempfile
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGE))

import experiment69_protocol as p  # noqa: E402

EXPECTED_KEYS = {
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


def test_worker() -> None:
    check(p.v2_prefix_sha256() == p.V2_PREFIX_SHA256,
          "the Exp69 worker starts with the Exp65 measurement program, version 2, unchanged")
    text = (PACKAGE / p.LEAN_FILE_NAME).read_text(encoding="utf-8")
    check('mode == "continue"' in text and "namespace Exp69" in text, "the worker has the continue mode")


def test_keys() -> None:
    for raw, expected in EXPECTED_KEYS.items():
        check(p.endpoint_keys(raw, "S", "N", 1)["key_text"] == expected, f"textual key as in Exp67: {raw[:12]!r}")
    a = {"key_text": "t", "key_struct": "s"}
    check(p.pair_class(a, {"key_text": "t", "key_struct": "s"}) == "both", "pair class both")
    check(p.pair_class(a, {"key_text": "t", "key_struct": "x"}) == "text_only", "pair class text only")
    check(p.pair_class(a, {"key_text": "x", "key_struct": "s"}) == "struct_only", "pair class structural only")
    check(p.pair_class(a, {"key_text": "x", "key_struct": "x"}) is None, "no pair when neither key agrees")
    lo, hi = p.wilson(0, 40)
    check(lo == 0.0 and abs(hi - 0.0876) < 1e-3, "Wilson interval for 0 of 40")


def test_rules() -> None:
    samples = [{"text": " simp  [h] "}, {"text": "simp [h]"}, {"text": ""}, {"text": "run_tac foo"}, {"text": "omega"}]
    check(p.model_continuations(samples) == ["simp [h]", "omega"], "model continuations: distinct, blocked dropped")
    check(p.probe_tactics(["h", "x", "h"]) == ["exact h", "clear h", "revert h", "exact x", "clear x", "revert x"],
          "name probes")
    check(p.sub_batches(100) == [16] and p.sub_batches(3000) == [8, 8], "16 samples per anchor")
    check(p.sample_seed("a", 0) == p.sample_seed("a", 0) != p.sample_seed("b", 0), "seeds are fixed per anchor")
    step = {"parseOk": True, "threw": False, "goalCount": 1, "errorMessages": 0, "proofHasSorry": False,
            "selfReference": False, "recursiveSelfUse": False}
    check(p.step_ok(step) and not p.step_ok(dict(step, errorMessages=1)) and not p.step_ok(dict(step, goalCount=0))
          and p.step_ok(dict(step, goalCount=0, kernelOk=True)) and not p.step_ok(dict(step, proofHasSorry=True)),
          "the strict rule for one step")
    check(len(p.PROGRAMS) == 23 and p.PROGRAMS[0] == "rfl" and p.PROGRAMS[-1] == "exact?", "the 23 programs")


if __name__ == "__main__":
    test_files()
    test_worker()
    test_keys()
    test_rules()
    print("EXP69 STATIC TESTS PASSED")
