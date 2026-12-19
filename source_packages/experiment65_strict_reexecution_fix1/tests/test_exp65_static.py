"""Static tests for Exp65 that need no Lean: python3 tests/test_exp65_static.py"""
from __future__ import annotations

import sys
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGE))

import hashlib  # noqa: E402
import json  # noqa: E402

from experiment65_protocol import (  # noqa: E402
    EXP51_LIVE_WORKER_SHA256, FIX, MZX_ROOT, PACKAGE_FILES, deduplicated_panel, file_sha256,
    implementation_group, normalize_text, normalize_text_exp51_legacy, strict_failure_reason,
    strict_success, tactic_head,
)
from compare_fix1 import compare_branch  # noqa: E402

# SHA-256 of the measurement program without its kernel check, the same for versions 1 and 2.
OUTSIDE_KERNEL_CHECK_SHA256 = "f0bbefb966ce23adc070fba299756df62ce9dd5e67907ac5c30d239ee18e6d74"

PANEL = ["rfl", "assumption", "trivial", "contradiction", "simp", "simpa", "simp_all", "aesop",
         "aesop?", "norm_num", "omega", "linarith", "nlinarith", "ring", "ring_nf", "positivity",
         "decide", "native_decide", "constructor", "ext", "fun_prop", "solve_by_elim", "exact?"]


def test_normalizers() -> None:
    assert normalize_text("x : Nat\n\n⊢  ?m.12 =  x✝3 ") == "x : Nat\n⊢ <GEN> = x<GEN>"
    # The archived Exp51 normalizer treats the letter t as whitespace and keeps generated names.
    assert normalize_text_exp51_legacy("x : Nat\n⊢ t = ?m.1") == "x : Na \n⊢ = ?m.1"


def test_heads_and_views() -> None:
    assert [tactic_head(t) for t in ("simp", "simp_all", "aesop?", "exact h", "rw [h]")] == \
        ["simp", "simp_all", "aesop?", "exact", "rw"]
    assert deduplicated_panel(PANEL) == ["rfl", "assumption", "trivial", "contradiction", "simp",
                                         "aesop", "norm_num", "omega", "linarith", "nlinarith", "ring",
                                         "positivity", "decide", "native_decide", "constructor", "ext",
                                         "fun_prop", "solve_by_elim"]
    assert implementation_group("aesop") == implementation_group("simp") == "simplifier"
    assert implementation_group("omega") == "omega"


def test_strict_rule() -> None:
    good = {"threw": False, "goalCount": 1, "errorMessages": 0, "proofHasSorry": False,
            "selfReference": False, "recursiveSelfUse": False, "kernelOk": None}
    ok = {"executable": True}
    assert strict_success(ok, good) and strict_failure_reason(ok, good) is None
    assert not strict_success({"executable": False}, good)
    assert strict_failure_reason(ok, good | {"errorMessages": 1}) == "error_message"
    assert strict_failure_reason(ok, good | {"proofHasSorry": True}) == "sorry"
    assert strict_failure_reason(ok, good | {"selfReference": True}) == "self_reference"
    assert strict_failure_reason(ok, good | {"recursiveSelfUse": True}) == "recursive_self_use"
    assert strict_failure_reason(ok, good | {"goalCount": 0, "kernelOk": None}) == "kernel"
    assert strict_success(ok, good | {"goalCount": 0, "kernelOk": True})
    assert strict_failure_reason(ok, good | {"threw": True, "goalCount": None}) == "strict_exception"


def test_lean_prefix_matches_exp51() -> None:
    exp51 = MZX_ROOT / "experiment51_external_repository_replication/experiment51_live_worker.py"
    if not exp51.is_file():
        print("skip: Exp51 live worker not found at", exp51)
        return
    assert file_sha256(exp51) == EXP51_LIVE_WORKER_SHA256
    text = exp51.read_text(encoding="utf-8")
    start = text.index("LEAN_SOURCE = r'''") + len("LEAN_SOURCE = r'''")
    lean = text[start:text.index("'''", start)]
    prefix = lean[:lean.index("abbrev CollectM := StateT (Array Result) IO")]
    prefix = prefix.replace("namespace Exp51Independent", "namespace Exp65Strict")
    ours = (PACKAGE / "Experiment65StrictWorker.lean").read_text(encoding="utf-8")
    assert ours.startswith(prefix), "the lenient path no longer equals the Exp51 source"


def test_measurement_program_is_version_2() -> None:
    text = (PACKAGE / "Experiment65StrictWorker.lean").read_text(encoding="utf-8")
    assert file_sha256(PACKAGE / "Experiment65StrictWorker.lean") == FIX["worker_sha256"]
    start = text.index("/-- Re-check a closing proof with the kernel")
    end = text.index("/-- Proof-term occurrences of the declaration")
    outside = text[:start] + text[end:]
    assert hashlib.sha256(outside.encode("utf-8")).hexdigest() == OUTSIDE_KERNEL_CHECK_SHA256


def test_kernel_cases_spec() -> None:
    spec = json.loads((PACKAGE / "tests/kernel_cases_expected.json").read_text(encoding="utf-8"))
    data = (PACKAGE / "tests" / spec["source"]).read_bytes()
    for case in spec["cases"]:
        anchor = case["anchor"].encode("utf-8")
        assert data.count(anchor) == 1, case["name"]
        start = data.index(anchor) + len(anchor)
        assert data[start:start + len(case["tactic_text"].encode("utf-8"))].decode("utf-8") == case["tactic_text"]
    accepted = {c["name"] for c in spec["cases"] if c["root"]["authored_strict_success"]}
    assert accepted == {"let_in_context", "have_with_type", "control_intro", "data_goal", "data_goal_with_let",
                        "universe_in_header"}
    for name in PACKAGE_FILES:
        assert (PACKAGE / name).is_file(), name


def _branch(goals, kernel_ok, success, text="A"):
    run = {"goalCount": goals, "kernelChecked": goals == 0, "kernelOk": kernel_ok, "endpoint": {"key_text": text}}
    if goals == 0 and kernel_ok is False:
        run["kernel_error"] = {"bytes": 60, "sha256": "1c39"}
    return {"tactic": "omega", "strict": run, "audit": dict(run), "strict_success": success,
            "strict_failure_reason": None if success else "kernel", "strict_changed": {"text": success}}


def test_fix1_comparison_rules() -> None:
    old = _branch(0, False, False)
    fixed = _branch(0, True, True)
    assert compare_branch(old, old) == ("same", [])
    assert compare_branch(old, fixed)[0] == "kernel"
    assert compare_branch(fixed, old)[0] == "unexpected"          # a passing kernel check may not change
    moved = _branch(0, True, True, text="B")
    assert compare_branch(old, moved)[0] == "unexpected"          # endpoints may not change
    open_goal = _branch(1, None, True)
    assert compare_branch(open_goal, dict(open_goal, strict_success=False))[0] == "unexpected"


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
