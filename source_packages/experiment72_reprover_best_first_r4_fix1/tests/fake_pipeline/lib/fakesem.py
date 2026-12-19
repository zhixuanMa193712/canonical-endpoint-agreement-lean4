"""Deterministic fake proof states for the Exp72 pipeline test.

A state is (level, variant, gen, name).
- ``gen`` is an internal detail. An integer gen prints as ``?m.<gen>``, which the
  text key replaces by <GEN>; the structure key keeps it. A state with a
  "broken" integer gen is a dead end, so the text key merges states that behave
  differently.
- gen ``"s"`` (a shadow) does not print at all: the shadow of an authored state
  has exactly its text, but another structure, and the authored step fails on
  it. ``decide`` at an authored state leads to the shadow of the next one, so a
  search that merges by text can keep the shadow and drop the real state.
- ``name`` is a hypothesis name: it changes the text, not the structure and not
  the behaviour.
The behaviour of a state depends on (level, variant, gen) only, so the
structure key and the both key never merge states that behave differently.
"""
import hashlib
import json
import os

SPEC = json.load(open(os.environ["FAKE_DOJO_SPEC"], encoding="utf-8"))
INITIAL = (0, 0, None, 0)
STRUCTURE_PREFIX = "exp70-structure-v1:"


def hv(*parts):
    return int(hashlib.sha256("\0".join(map(str, parts)).encode()).hexdigest()[:8], 16)


def text(name, state):
    level, variant, gen, hyp = state
    t = f"case {name}\n{'xy'[hyp]} : ℕ\n⊢ goal level {level} variant {variant}"
    if isinstance(gen, int):
        t += f" ?m.{gen}"
    return t


def structure(name, state):
    """(key, visited nodes, error) as the Exp70 REPL would answer."""
    level, variant, gen, _ = state
    if SPEC[name].get("structure_fails") and variant == 2:
        return None, 0, "fake structure failure"
    digest = hashlib.sha256(json.dumps([name, level, variant, gen]).encode()).hexdigest()[:32]
    return STRUCTURE_PREFIX + digest, 10 + level, None


def step(name, state, tactic, lean=False):
    spec = SPEC[name]
    w = spec["witness"]
    d = len(w)
    level, variant, gen, hyp = state
    if lean and tactic == "aesop":
        return ("error",)  # proofs by aesop do not survive recompilation in this fake
    if gen == "s":
        if level < d and tactic == w[level]:
            return ("error",)  # the authored step fails on the shadow
        if tactic in ("simp", "rfl", "decide"):
            return ("error",)
    broken = isinstance(gen, int) and hv("broken", gen) % 2 == 1
    if broken:
        return ("error",)  # same text key as its group, but a dead end
    if isinstance(gen, int) and variant != 0 and tactic in ("simp", "rfl"):
        return ("state", (level, 0, None, hyp))
    if level < d and tactic == w[level] and variant == 0 and gen is None:
        return ("proved",) if level == d - 1 else ("state", (level + 1, 0, None, hyp))
    if tactic == "omega" and variant == 1:
        return ("timeout",)
    if tactic == "decide" and variant == 0 and gen is None and level < d - 1:
        return ("state", (level + 1, 0, "s", hyp))  # the shadow of the next authored state
    if tactic == "norm_num" and variant == 0 and gen is None and level >= 1:
        return ("state", (level, 0, "s", hyp))  # a shadow: prints like this state, behaves differently
    if tactic == "aesop" and level == d - 1 and spec.get("aesop_finishes"):
        return ("proved",)
    r = hv(name, level, variant, gen, tactic) % 10
    if r <= 2:
        return ("error",)
    if r == 3:
        return ("state", (level, variant, gen, 1 - hyp))  # another name, the same structure
    if r <= 5:
        return ("state", (level, (variant + 1) % 3, None, hyp))
    if r == 6:
        return ("state", (level, variant, hv(tactic, level) % 1000, hyp))
    if r == 7:
        return ("state", (min(level + 1, d - 1), variant, None, hyp)) if variant != 0 else ("state", (level, 3, None, hyp))
    if r == 8 and level >= 1:
        return ("state", (level - 1, 0, None, hyp))
    return ("error",)
