"""Static tests for Exp66 that need no Lean: python3 tests/test_exp66_static.py"""
from __future__ import annotations

import hashlib
import json
import random
import sys
from collections import Counter
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGE))

from experiment66_protocol import (  # noqa: E402
    ALTERNATIVE_LIBRARY, ENUMERATE_FILE_NAME, EXP65_LEAN_WORKER_SHA256, FIX, PACKAGE_FILES, QUOTAS, STRATA,
    deduplicated_panel,
    expected_alternatives, file_sha256, read_json, selection_key, strict_failure_reason, strict_success,
    stratum_of,
)
from build_exp66_pool import pool_from_file, step_numbers  # noqa: E402
from qualify_exp66 import select_repository  # noqa: E402
import audit_exp66  # noqa: E402
from compare_fix1 import compare_branch  # noqa: E402

# SHA-256 of the measurement program without its kernel check, the same for versions 1 and 2.
OUTSIDE_KERNEL_CHECK_SHA256 = "f0bbefb966ce23adc070fba299756df62ce9dd5e67907ac5c30d239ee18e6d74"


def text_block(path: Path, begin: str, end: str) -> str:
    text = path.read_text(encoding="utf-8")
    return text[text.index(begin):text.index(end)]


def test_measurement_worker_is_exp65() -> None:
    assert file_sha256(PACKAGE / "Experiment65StrictWorker.lean") == EXP65_LEAN_WORKER_SHA256


def test_enumeration_renders_like_the_measurement_worker() -> None:
    measure = PACKAGE / "Experiment65StrictWorker.lean"
    enum = PACKAGE / ENUMERATE_FILE_NAME
    assert text_block(measure, "namespace TextState", "end TextState") == \
        text_block(enum, "namespace TextState", "end TextState")
    head = measure.read_text(encoding="utf-8").split("namespace Exp65Strict")[0]
    assert enum.read_text(encoding="utf-8").split("namespace Exp66Enumerate")[0] == head


def test_panels() -> None:
    assert len(ALTERNATIVE_LIBRARY) == 32
    first = expected_alternatives("exact h")
    assert first == list(ALTERNATIVE_LIBRARY[:23]) and first[-1] == "exact?"
    simp = expected_alternatives("simp")
    assert len(simp) == 23 and "simp" not in simp and simp[-1] == "apply_assumption"
    assert deduplicated_panel(first)[:6] == ["rfl", "assumption", "trivial", "contradiction", "simp", "aesop"]


def test_strata_and_keys() -> None:
    assert [stratum_of(n) for n in (1, 2, 3, 5, 6, 40)] == \
        [None, "step_2", "steps_3_5", "steps_3_5", "steps_6_plus", "steps_6_plus"]
    assert selection_key("a/b", "F.lean", "t", 1, 2) == selection_key("a/b", "F.lean", "t", 1, 2)
    assert selection_key("a/b", "F.lean", "t", 1, 2) != selection_key("a/b", "F.lean", "t", 1, 3)
    assert sum(QUOTAS["case_series"].values()) == 24 and sum(QUOTAS["strict_frame"].values()) == 8


def test_step_numbers_ignore_bullets_and_repeated_starts() -> None:
    nodes = [{"start": s, "parentKind": "Lean.Parser.Tactic.tacticSeq1Indented", "kind": k, "atom": k == "«;»"}
             for s, k in ((10, "x"), (10, "y"), (20, "Lean.cdot"), (22, "x"), (25, "«;»"), (26, "null"), (30, "x"))]
    assert step_numbers(nodes) == {10: 1, 22: 2, 30: 3}


def test_pool_rules_on_the_stored_enumeration() -> None:
    spec = read_json(PACKAGE / "tests/intermediate_cases_expected.json")
    counts: Counter = Counter()
    entries = pool_from_file("test/IntermediateCases", "strict_frame", "test", "IntermediateCases.lean", "test",
                             (PACKAGE / "tests" / spec["source"]).read_bytes(), spec["enumeration"], set(), counts)
    rows = [[e["decl_name"], e["target_pos"], e["target_end_pos"], e["step"], e["stratum"], e["authored_tactic"]]
            for e in entries]
    assert rows == spec["pool"], rows
    assert dict(sorted(counts.items())) == spec["counts"]


def test_strict_rule_is_exp65() -> None:
    good = {"threw": False, "goalCount": 1, "errorMessages": 0, "proofHasSorry": False,
            "selfReference": False, "recursiveSelfUse": False, "kernelOk": None}
    ok = {"executable": True}
    assert strict_success(ok, good) and strict_failure_reason(ok, good) is None
    assert strict_failure_reason(ok, good | {"selfReference": True}) == "self_reference"
    assert strict_failure_reason(ok, good | {"goalCount": 0, "kernelOk": None}) == "kernel"


class FakeQualifier:
    def __init__(self, outcome: dict[str, bool]):
        self.outcome = outcome

    def wave(self, entries, cache):
        for e in entries:
            cache.setdefault(e["rid"], {"worker_ok": self.outcome[e["rid"]], "record_sha256": e["rid"]})


def test_selection_matches_the_independent_rule() -> None:
    rng = random.Random(7)
    for trial in range(40):
        frame = "case_series" if trial % 2 else "strict_frame"
        pool, outcome = [], {}
        for i in range(rng.randrange(5, 60)):
            rid = f"r{trial}_{i}"
            pool.append({"slug": "o/r", "rid": rid, "stratum": rng.choice(STRATA),
                         "theorem_key": f"t{rng.randrange(12)}", "selection_key": f"{rng.random():.12f}"})
            outcome[rid] = rng.random() < 0.7
        pool.sort(key=lambda e: (STRATA.index(e["stratum"]), e["selection_key"]))
        result = select_repository(FakeQualifier(outcome), {"slug": "o/r", "frame": frame}, pool)
        mine = [e["rid"] for s in STRATA for e in sorted(result["selected"][s], key=lambda e: e["selection_key"])]
        qualified = {rid: outcome[rid] for rid in result["qualification_rows"]}
        roots, spares, missing = audit_exp66.rederive_selection(pool, qualified, {"o/r": frame})
        assert not missing and roots == mine, (trial, roots, mine)
        if result["spares"]:
            assert spares["o/r"] == result["spares"][0]["rid"]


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
