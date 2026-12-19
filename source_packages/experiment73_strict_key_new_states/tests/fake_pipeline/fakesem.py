"""A small stand-in for Lean used by the Exp73 fake pipeline (tests/fake_pipeline/harness.py).

States are printed, encoded and changed by fixed rules chosen so that every case the analysis
must handle occurs:
- simp, aesop, simp_all and norm_num reach the same printed state with the same structure, but
  norm_num leaves a hidden difference (a strict pair with a hidden difference);
- ring and ring_nf print the same state with different structure (a text_only pair);
- intro x and intro y give the same structure with different names (a struct_only pair);
- norm_num adds 2 to the number in _fvar.N and the others 1 (only the old normalization sees it);
- on a hidden difference, ring_nf succeeds idly on one side, linarith succeeds on one side only,
  and decide reaches different states at some roots (real failures of the strict comparison).
A composed step (see compose in experiment73_protocol.py) runs its parts one after the other.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

COMPOSED_RE = re.compile(r"\((.*?)\n\)")


def h(text: str, n: int = 6) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:n]


def root_state(source: str, pos: int) -> dict[str, Any]:
    return {"goal": "R" + h(f"{source}|{pos}"), "names": ["h"], "hidden": 0, "variant": 0, "fvar": 0, "done": False}


def render(s: dict[str, Any]) -> tuple[str, str, str, int]:
    if s["done"]:
        return "no goals", "S|done", "N|done", 0
    lines = [f"{n} : P{n}" for n in s["names"]] + ["inst✝ : Fact True"]
    tail = f" (_fvar.{1000 + s['fvar']})" if s["fvar"] else ""
    raw = "\n".join(lines) + f"\n⊢  G{s['goal']}{tail}"
    struct = f"S|{s['goal']}|{len(s['names'])}|{s['variant']}"
    named = f"N|{s['goal']}|{','.join(s['names'])}|{s['variant']}"
    return raw, struct, named, 1


def parts(tactic: str) -> list[str]:
    if tactic.startswith("((") and tactic.endswith("\n))"):
        return COMPOSED_RE.findall(tactic[1:-1])
    return [tactic]


def step(s: dict[str, Any], tactic: str) -> tuple[dict[str, Any] | None, str | None]:
    """(new state, error); error 'parse' or 'tactic' or 'sorry'."""
    t = " ".join(tactic.split("--")[0].split())
    if "@@" in t:
        return None, "parse"
    if t == "sorry":
        return dict(s, done=True), "sorry"
    head = t.split(" ")[0]
    if s["done"]:
        return None, "tactic"
    if head in ("simp", "aesop", "simp_all", "norm_num", "aesop?"):
        return dict(s, goal=h(s["goal"] + "S", 4), hidden=1 if head == "norm_num" else s["hidden"],
                    variant=0, fvar=s["fvar"] + (2 if head == "norm_num" else 1)), None
    if head in ("ring", "ring_nf"):
        if head == "ring_nf" and s["hidden"] == 1 and s["goal"].endswith(tuple("0123456789")):
            return dict(s), None  # idle: no visible change
        if head == "ring_nf" and s["hidden"] == 0 and s["goal"].endswith(tuple("0123456789")):
            return None, "tactic"
        return dict(s, goal=h(s["goal"] + "R", 4), variant=1 if head == "ring_nf" else 0), None
    if head == "intro" and len(t.split()) == 2:
        return dict(s, goal=h(s["goal"] + "I", 4), names=s["names"] + [t.split()[1]]), None
    if head == "omega":
        return dict(s, done=True), None
    if head == "linarith":
        return (dict(s, done=True), None) if s["hidden"] == 0 else (None, "tactic")
    if head == "decide":
        if s["goal"][:1] in "0123":
            return dict(s, goal=h(s["goal"] + "D" + str(s["hidden"]), 4)), None
        return None, "tactic"
    if head == "exact" and len(t.split()) == 2:
        return (dict(s, done=True), None) if t.split()[1] in s["names"] else (None, "tactic")
    if head == "clear" and len(t.split()) == 2:
        n = t.split()[1]
        return (dict(s, names=[x for x in s["names"] if x != n]), None) if n in s["names"] else (None, "tactic")
    if head == "revert" and len(t.split()) == 2:
        n = t.split()[1]
        if n not in s["names"]:
            return None, "tactic"
        return dict(s, goal=h(s["goal"] + "V" + n, 4), names=[x for x in s["names"] if x != n]), None
    return None, "tactic"


def run(s: dict[str, Any], tactic: str) -> tuple[dict[str, Any] | None, str | None]:
    for part in parts(tactic):
        s, err = step(s, part)
        if err is not None and err != "sorry":
            return None, err
        if err == "sorry":
            return s, "sorry"
    return s, None


def record(tactic: str, s: dict[str, Any] | None, err: str | None, with_names: bool) -> dict[str, Any]:
    base = {"tactic": tactic, "parseOk": err != "parse", "threw": False, "goalCount": None, "error": None,
            "afterText": None, "afterStruct": None, "afterNamed": None, "errorMessages": 0, "warningMessages": 0,
            "firstError": None, "proofHasSorry": None, "selfReference": None, "recursiveSelfUse": None,
            "kernelChecked": False, "kernelOk": None, "kernelError": None, "mainGoalNames": []}
    if err in ("parse", "tactic"):
        base.update({"threw": True, "error": ("parse: bad" if err == "parse" else "tactic failed")})
        return base
    raw, struct, named, goals = render(s)
    base.update({"goalCount": goals, "afterText": raw, "afterStruct": struct, "afterNamed": named,
                 "proofHasSorry": err == "sorry", "selfReference": False, "recursiveSelfUse": False,
                 "kernelChecked": goals == 0, "kernelOk": True if goals == 0 else None,
                 "mainGoalNames": list(s["names"]) if with_names and goals else []})
    return base


def ok(rec: dict[str, Any]) -> bool:
    return (rec["parseOk"] and not rec["threw"] and rec["goalCount"] is not None and rec["errorMessages"] == 0
            and rec["proofHasSorry"] is False and (rec["goalCount"] != 0 or rec["kernelOk"] is True))


def handle(request_path: str) -> None:
    req = json.loads(Path(request_path).read_text(encoding="utf-8"))
    out = Path(req["output"])
    out.parent.mkdir(parents=True, exist_ok=True)
    source, pos = req["source"], int(req["targetPos"])
    lines = []
    if "notfound" in req["declName"]:
        lines.append({"kind": "root", "targetFound": False, "pos": pos, "endPos": req["targetEndPos"],
                      "declName": req["declName"]})
        lines.append({"kind": "end", "branches": 0})
    else:
        r = root_state(Path(source).name + req["declName"], pos)
        authored = "simp"
        original, _ = run(r, authored)
        failing = "FAILQ" in req["declName"] or pos % 50 == 49  # roots that must not qualify
        auth_state, err = run(r, "omega" if failing else authored)
        before = render(r)
        after = render(original)
        root = {"kind": "root", "targetFound": True, "pos": pos, "endPos": req["targetEndPos"],
                "declName": req["declName"],
                "position": {"parentKind": "seq", "firstInSequence": pos % 2 == 0, "goalIsBlockStart": pos % 2 == 0,
                             "blockIsFirstInCommand": True, "theoremStart": pos % 2 == 0},
                "envMode": "env_before", "maxHeartbeats": 200000, "preGoalCount": 1,
                "beforeText": before[0], "beforeStruct": before[1], "beforeNamed": before[2],
                "originalAfterText": after[0], "originalAfterStruct": after[1], "originalGoalCount": after[3],
                "authored": record("<authored>", auth_state, err, False), "branches": len(req["branches"])}
        lines.append(root)
        for index, b in enumerate(req["branches"]):
            s, err = run(r, b["tactic"])
            rec = record(b["tactic"], s, err, True)
            line = {"kind": "branch", "index": index, "branch": rec, "continued": False, "continuations": []}
            if ok(rec) and rec["goalCount"] and b["continuations"]:
                line["continued"] = True
                line["continuations"] = [record(c, *run(s, c), False) for c in b["continuations"]]
            lines.append(line)
        lines.append({"kind": "end", "branches": len(req["branches"])})
    out.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in lines), encoding="utf-8")


if __name__ == "__main__":
    handle(sys.argv[-1])
