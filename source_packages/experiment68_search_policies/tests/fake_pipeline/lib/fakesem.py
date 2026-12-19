"""Deterministic fake proof states for the Exp68 pipeline test."""
import hashlib
import json
import os

SPEC = json.load(open(os.environ["FAKE_DOJO_SPEC"], encoding="utf-8"))


def hv(*parts):
    return int(hashlib.sha256("\0".join(map(str, parts)).encode()).hexdigest()[:8], 16)


def text(name, state):
    level, variant, gen = state
    t = f"case {name}\nx : ℕ\n⊢ goal level {level} variant {variant}"
    if gen is not None:
        t += f" ?m.{gen}"
    return t


def step(name, state, tactic, lean=False):
    spec = SPEC[name]
    w = spec["witness"]
    d = len(w)
    level, variant, gen = state
    if lean and tactic == "aesop":
        return ("error",)  # proofs by aesop do not survive recompilation in this fake
    broken = gen is not None and hv("broken", gen) % 2 == 1
    if broken:
        return ("error",)  # same key as its group, but a dead end: the key does not stand for this state
    if gen is not None and variant != 0 and tactic in ("simp", "rfl"):
        return ("state", (level, 0, None))
    if level < d and tactic == w[level] and variant == 0 and not broken:
        return ("proved",) if level == d - 1 else ("state", (level + 1, 0, None))
    if tactic == "omega" and variant == 1:
        return ("timeout",)
    if tactic == "aesop" and level == d - 1 and spec.get("aesop_finishes"):
        return ("proved",)
    r = hv(name, level, variant, gen, tactic) % 10
    if r <= 3:
        return ("error",)
    if r <= 5:
        return ("state", (level, (variant + 1) % 3, None))
    if r == 6:
        return ("state", (level, variant, hv(tactic, level) % 1000))
    if r == 7:
        return ("state", (min(level + 1, d - 1), variant, None)) if variant != 0 else ("state", (level, 3, None))
    if r == 8 and level >= 1:
        return ("state", (level - 1, 0, None))
    return ("error",)
