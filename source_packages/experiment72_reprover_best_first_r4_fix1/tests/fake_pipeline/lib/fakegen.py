"""A deterministic stand-in for the ReProver tactic generator, for the Exp72 pipeline test.

It reads only the printed state, as the real model does. The proposals are a
fixed vocabulary in an order and with scores derived from the text, plus the
authored step of the level the text shows (the fake "model" has learned the
proofs). ``decide`` (which leads to a shadow, see fakesem) often outranks the
authored step, so a search that merges by text can lose a proof here. The
output also holds a repeated tactic, a tactic with premise marks and ``sorry``,
which the package must clean, collapse and block. With FAKE_GENERATOR_EXIT_ONCE
set to "N:marker", the first server exits after N requests and leaves the
marker file, to test that the runner starts a new server.
"""
import hashlib
import json
import os
import re

SPEC = json.load(open(os.environ["FAKE_DOJO_SPEC"], encoding="utf-8"))
VOCABULARY = ["simp", "rfl", "norm_num", "omega", "aesop", "linarith", "trivial", "simp_all", "decide", "intro h"]
STATE_RE = re.compile(r"case (\S+)\n.*goal level (\d+) variant (\d+)", re.S)
_calls = {"n": 0}


def hv(*parts):
    return int(hashlib.sha256("\0".join(map(str, parts)).encode()).hexdigest()[:8], 16)


class FakeBackend:
    def __init__(self, model_dir, spec):
        if not (model_dir / "model.safetensors").is_file():
            raise RuntimeError("no model file")
        self.versions = {"fake": True}

    def generate(self, state):
        _calls["n"] += 1
        once = os.environ.get("FAKE_GENERATOR_EXIT_ONCE")
        if once:
            limit, marker = once.split(":", 1)
            if _calls["n"] > int(limit) and not os.path.exists(marker):
                open(marker, "w").close()
                os._exit(3)
        match = STATE_RE.search(state)
        texts = sorted(VOCABULARY, key=lambda t: hv(state, t))
        if match:
            name, level, variant = match.group(1), int(match.group(2)), int(match.group(3))
            witness = SPEC.get(name, {}).get("witness", [])
            if level < len(witness) and variant == 0:
                texts.insert(hv("rank", state) % 4, witness[level])
        texts = texts + ["<a>simp</a>", "sorry", texts[0]]
        scores = [-0.1 * i - (hv("score", state, i) % 100) / 1000.0 for i in range(len(texts))]
        return {"texts": texts, "scores": scores, "input_tokens": len(state.encode()), "truncated": False}
