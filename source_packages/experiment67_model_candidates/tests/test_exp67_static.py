"""Static tests for Exp67 that need neither Lean nor a GPU: python3 tests/test_exp67_static.py"""
from __future__ import annotations

import hashlib
import json
import random
import sys
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGE))

from experiment67_protocol import (  # noqa: E402
    CHUNK_SIZE, EXP65_LEAN_WORKER_SHA256, MODELS, PACKAGE_FILES, SAMPLES_PER_ROOT, build_candidates,
    candidate_key, chunks,
    file_sha256, group_of, prompt_for, sample_seed, strict_failure_reason, strict_success, sub_batches,
)
from analyze_exp67 import measure  # noqa: E402
from generate_exp67 import generate_root, reusable  # noqa: E402
import audit_exp67  # noqa: E402

# SHA-256 of the measurement program without its kernel check, the same for versions 1 and 2.
OUTSIDE_KERNEL_CHECK_SHA256 = "f0bbefb966ce23adc070fba299756df62ce9dd5e67907ac5c30d239ee18e6d74"


def test_measurement_worker_is_exp65() -> None:
    assert file_sha256(PACKAGE / "Experiment65StrictWorker.lean") == EXP65_LEAN_WORKER_SHA256


def test_prompts_and_batches() -> None:
    assert prompt_for("bfs_prover_v2_7b", "x : Nat\n⊢ x = x") == "x : Nat\n⊢ x = x:::"
    assert prompt_for("reprover_byt5_small", "⊢ True") == "⊢ True"
    for n in (10, 1024, 1025, 2048, 2049, 9000):
        assert sum(sub_batches("causal", n)) == SAMPLES_PER_ROOT
    assert sub_batches("causal", 100) == [32, 32] and sub_batches("causal", 1024) == [32, 32]
    assert sub_batches("causal", 1025) == [16] * 4 and sub_batches("causal", 2048) == [16] * 4
    assert sub_batches("causal", 2049) == [8] * 8 and sub_batches("causal", 5000) == [8] * 8
    assert sub_batches("seq2seq", 5000) == [64]
    assert sample_seed("m", "r", 0) == sample_seed("m", "r", 0) != sample_seed("m", "r", 1)
    assert MODELS["reprover_byt5_small"]["max_input_tokens"] == 2300


def test_candidates() -> None:
    samples = [{"index": i, "text": t, "logprob": -1.0} for i, t in enumerate(
        [" simp ", "simp", "simp  [h]", "simp [h]", "", "run_tac foo", "ring", "ring", "ring", "omega"])]
    cands, excluded = build_candidates(samples)
    assert [c["text"] for c in cands] == ["simp", "simp  [h]", "ring", "omega"]
    assert [c["count"] for c in cands] == [2, 2, 3, 1]
    assert excluded == {"empty": 1, "blocked": 1}
    assert candidate_key("a \n b") == "a b"
    assert all(c["top16"] for c in cands)
    assert [len(x) for x in chunks([str(i) for i in range(70)])] == [CHUNK_SIZE, CHUNK_SIZE, 6]


def test_candidates_match_the_independent_rule() -> None:
    rng = random.Random(3)
    pool = ["simp", "simp [h]", "rw [h]", " rw  [h] ", "ring", "", "exact h", "linarith", "nlinarith [sq_nonneg x]",
            "run_cmd x", "omega", "aesop", "norm_num", "field_simp", "decide"]
    for _ in range(50):
        samples = [{"index": i, "text": rng.choice(pool) + rng.choice(["", " ", "\n"])} for i in range(64)]
        mine = [(c["text"], c["count"], c["top16"]) for c in build_candidates(samples)[0]]
        assert mine == audit_exp67.derive_candidates(samples)


def test_groups() -> None:
    assert group_of("rw") == group_of("nth_rewrite") == "rewriting"
    assert group_of("field_simp") == group_of("simp") == group_of("aesop") == "simplifier"
    assert group_of("linarith") == "linarith" and group_of("omega") == "omega"


def test_strict_rule_is_exp65() -> None:
    good = {"threw": False, "goalCount": 1, "errorMessages": 0, "proofHasSorry": False,
            "selfReference": False, "recursiveSelfUse": False, "kernelOk": None}
    ok = {"executable": True}
    assert strict_success(ok, good) and strict_failure_reason(ok, good) is None
    assert strict_failure_reason(ok, good | {"proofHasSorry": True}) == "sorry"


def branch(tactic: str, end: str | None, goals: int = 1) -> dict:
    endpoint = {"key_struct": end, "key_text": end, "goal_count": goals} if end else None
    return {"tactic": tactic, "strict_success": end is not None, "lenient": {"executable": end is not None,
            "endpoint": endpoint}, "strict": {"endpoint": endpoint}}


def test_measure() -> None:
    initial = {"key_struct": "S0", "key_text": "S0"}
    branches = [branch("simp", "A"), branch("simp [h]", "A"), branch("simpa using h", "A"),
                branch("rw [h]", "B"), branch("nth_rewrite 1 [h]", "B"), branch("ring", "C"),
                branch("omega", "D", 0), branch("decide", "D", 0), branch("rfl", None), branch("exact h", "S0")]
    m = measure(branches, initial, "strict", "struct", 10)
    assert (m["k"], m["u"], m["terminal_successes"]) == (6, 3, 2)
    assert m["duplicate_share"] == 0.5 and m["saved_calls"] == 30
    assert m["positive"] and m["nonterminal_positive"] and m["nonterminal_positive_two_names"]
    assert m["classes"] == {"same_name": True, "same_group": True, "cross_group": False}
    assert m["composition"] == {"same_name": 1, "same_group": 2}


def test_measurement_program_is_version_2() -> None:
    text = (PACKAGE / "Experiment65StrictWorker.lean").read_text(encoding="utf-8")
    assert file_sha256(PACKAGE / "Experiment65StrictWorker.lean") == EXP65_LEAN_WORKER_SHA256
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


class FakeBackend:
    max_positions = 200

    def __init__(self):
        self.vocab = ["simp", "ring", "omega", "rfl", "exact h"]

    def encode(self, prompt):
        return prompt, len(prompt.split()), False

    def sample(self, encoded, size, seed):
        rng = random.Random(seed)
        return [([rng.randrange(len(self.vocab))], rng.random() < 0.9) for _ in range(size)]

    def score(self, encoded, sequences, finished):
        return [-float(len(s)) for s in sequences]

    def decode(self, tokens):
        return " ".join(self.vocab[t] for t in tokens)


def test_generation_orchestration() -> None:
    entry = {"root_id": "exp65:strict_frame:r1", "state": "x : Nat\n⊢ x = x", "state_sha256": "s"}
    record = generate_root(FakeBackend(), "bfs_prover_v2_7b", entry)
    assert record["status"] == "ok" and len(record["samples"]) == SAMPLES_PER_ROOT
    assert [b["size"] for b in record["sub_batches"]] == [32, 32]
    assert all(isinstance(s["logprob"], float) and s["text"] for s in record["samples"])
    again = generate_root(FakeBackend(), "bfs_prover_v2_7b", entry)
    assert [s["text"] for s in again["samples"]] == [s["text"] for s in record["samples"]]
    long = dict(entry, state=" ".join(["w"] * 80))
    assert generate_root(FakeBackend(), "bfs_prover_v2_7b", long)["status"] == "prompt_too_long"
    assert reusable(record, "bfs_prover_v2_7b", entry)
    assert not reusable(dict(record, sub_batches=[{"size": 16, "seed": 0}] * 4), "bfs_prover_v2_7b", entry)
    assert not reusable(dict(record, status="error"), "bfs_prover_v2_7b", entry)
    assert not reusable(record, "bfs_prover_v2_7b", dict(entry, state_sha256="other"))


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
