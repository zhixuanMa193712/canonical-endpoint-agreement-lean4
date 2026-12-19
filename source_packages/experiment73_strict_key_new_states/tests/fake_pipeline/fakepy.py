#!/usr/bin/env python3
"""Test stand-in for the Python of run_exp73_chain.sh (chain test only; never used on the server).

`fakepy.py SCRIPT ARGS...` runs a package script as python3 would, and `fakepy.py -c CODE`
runs CODE, after three changes the fake pipeline needs:
- the archive and model hashes of the fake inputs, from the environment variable FAKE_EXP73_HASHES;
- a stand-in for BFS-Prover-V2 in generate_exp73.py, as in harness.py;
- a stub for the Lean test cases of the pilot freeze, which need real Lean, as in harness.py.
Scripts outside the package folder (the tests) run unchanged.
"""
from __future__ import annotations

import importlib
import json
import os
import random
import sys
import textwrap
from pathlib import Path

HERE = Path(__file__).resolve().parent
PACKAGE = HERE.parents[1]
VOCAB = ["simp", "aesop", "norm_num", "ring", "ring_nf", "intro x", "intro y", "omega", "linarith", "decide",
         "simp_all", "exact h", "sorry", "#eval 1", "nlinarith [sq_nonneg (x)]", "", "intro x -- c"]


class FakeBackend:
    versions = {"fake": True}
    max_positions = 4096

    def __init__(self, path=None, device=None):
        pass

    def encode(self, prompt):
        return prompt, max(1, len(prompt) // 4)

    def sample(self, encoded, size, seed):
        rng = random.Random(seed)
        return [([rng.randrange(len(VOCAB))], True) for _ in range(size)]

    def decode(self, tokens):
        return VOCAB[tokens[0]]


def stub_cases(out_dir):
    return {"continuation_cases_matched": True, "prefix_cases_agree": True, "matched": True,
            "stdout_tail": "fake pipeline: the Lean cases need real Lean", "stderr_tail": ""}


def patch_protocol() -> None:
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(PACKAGE))
    import experiment73_protocol as p
    hashes = json.loads(os.environ["FAKE_EXP73_HASHES"])
    for key, sha in hashes["archives"].items():
        p.ARCHIVES[key]["sha256"] = sha
    p.GENERATION_SPEC["files_sha256"] = hashes["model"]


def main() -> None:
    args = sys.argv[1:]
    if args[:1] == ["-c"]:
        patch_protocol()
        sys.argv = ["-c"] + args[2:]
        exec(compile(args[1], "<chain -c>", "exec"), {"__name__": "__main__"})
        return
    script = Path(args[0]).resolve()
    if script.parent != PACKAGE:
        os.execv(sys.executable, [sys.executable, str(script), *args[1:]])
    patch_protocol()
    sys.argv = [str(script), *args[1:]]
    module = importlib.import_module(script.stem)
    if script.stem == "freeze_exp73":
        module.run_cases = stub_cases
    if script.stem == "generate_exp73":
        module.TransformersBackend = FakeBackend
    _, found, block = script.read_text(encoding="utf-8").partition('\nif __name__ == "__main__":\n')
    if not found:
        raise SystemExit(f"no main block in {script}")
    exec(compile(textwrap.dedent(block), str(script), "exec"), module.__dict__)


if __name__ == "__main__":
    main()
