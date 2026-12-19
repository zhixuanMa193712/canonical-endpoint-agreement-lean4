"""Derive the Exp70 REPL from LeanDojo's own REPL file.

LeanDojo talks to Lean through ``Lean4Repl.lean``, which it placed in the traced
repository. After every tactic that file prints the new tactic state with
``Meta.ppGoal``. Exp70 needs, for the same state, the structure key as well.
The Exp70 REPL is therefore the file of the traced repository with these
changes and no other:

1. it imports ``Exp70Structure`` (lean/Exp70Structure.lean of this package);
2. its namespace is ``Exp70Dojo`` and its tactic is ``exp70_repl``, so that it
   can be imported next to the original, which LeanDojo always imports;
3. a response has three more fields, ``structKey``, ``structVisited`` and
   ``structError``;
4. the initial state and every new tactic state get the structure key, computed
   after the state was saved and printed.

Each change replaces a fixed piece of text that must occur an exact number of
times; if the file of the traced repository does not have these pieces, the
patch refuses. The tactic execution, the error handling, the proof validation
and the printing are the original lines, untouched.
"""
from __future__ import annotations

import hashlib

# Lean4Repl.lean of LeanDojo 4.20.0 (also the file on the main branch in November 2026).
REFERENCE_REPL_SHA256 = "3819b7c11dcd19413932956652dbcd969aa06065fa5ec45dfa304ecad1406802"

KEY_FUNCTION = '''/-- Exp70: the structure key of a tactic state. It only reads the state; an exception becomes
an error string, so that the REPL answers as the original does in every other respect. --/
def exp70Key (ts : Tactic.SavedState) : TacticM (Option String × Option Nat × Option String) := do
  try
    let (key, visited) ← Exp70.Structure.encode ts.tactic.goals
    return (some key, some visited, none)
  catch ex =>
    return (none, none, some (← ex.toMessageData.toString))


'''

# (old text, new text, number of occurrences required)
REPLACEMENTS: tuple[tuple[str, str, int], ...] = (
    ("import Lean.Elab.Frontend\n",
     "import Lean.Elab.Frontend\nimport Exp70Structure\n", 1),
    ("namespace LeanDojo\n", "namespace Exp70Dojo\n", 1),
    ("end LeanDojo\n", "end Exp70Dojo\n", 1),
    ("LeanDojo.loop", "Exp70Dojo.loop", 2),
    ('/-- The `lean_dojo_repl` tactic. --/\n'
     'elab "lean_dojo_repl" : tactic => LeanDojo.TacticRepl.repl',
     '/-- The `exp70_repl` tactic. --/\n'
     'elab "exp70_repl" : tactic => Exp70Dojo.TacticRepl.repl', 1),
    ('/-- The `#lean_dojo_repl` command. --/\n'
     'elab "#lean_dojo_repl" : command => LeanDojo.CommandRepl.repl',
     '/-- The `#exp70_repl` command. --/\n'
     'elab "#exp70_repl" : command => Exp70Dojo.CommandRepl.repl', 1),
    ("  error: Option String := none\nderiving ToJson\n",
     "  error: Option String := none\n"
     "  /-- Exp70: structure key of the new tactic state. --/\n"
     "  structKey : Option String := none\n"
     "  /-- Exp70: expression nodes visited while computing the key. --/\n"
     "  structVisited : Option Nat := none\n"
     "  /-- Exp70: the exception, if the key could not be computed. --/\n"
     "  structError : Option String := none\n"
     "deriving ToJson\n", 1),
    ("/-- Initialize the REPL. --/\nprivate def initializeTacticRepl",
     KEY_FUNCTION + "/-- Initialize the REPL. --/\nprivate def initializeTacticRepl", 1),
    ("  let ts_str ← ppTacticState ts\n"
     "  let res : Response := {sid := some 0, tacticState := ts_str}\n",
     "  let ts_str ← ppTacticState ts\n"
     "  let (sk, sv, se) ← exp70Key ts\n"
     "  let res : Response := {sid := some 0, tacticState := ts_str, structKey := sk, "
     "structVisited := sv, structError := se}\n", 1),
    ("        let ts'_str ← ppTacticState ts'\n"
     "        let next_tsid ← getNextSid TacticReplM\n"
     "        insertTacticState ts'\n"
     "        return {sid := next_tsid, tacticState := ts'_str}\n",
     "        let ts'_str ← ppTacticState ts'\n"
     "        let (sk, sv, se) ← exp70Key ts'\n"
     "        let next_tsid ← getNextSid TacticReplM\n"
     "        insertTacticState ts'\n"
     "        return {sid := next_tsid, tacticState := ts'_str, structKey := sk, "
     "structVisited := sv, structError := se}\n", 1),
)

# After the patch nothing may refer to the original namespace or tactic.
FORBIDDEN_AFTER = ("LeanDojo", "lean_dojo_repl")


class ReplPatchError(ValueError):
    pass


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def patch_repl(source: str) -> str:
    """The Exp70 REPL derived from the text of LeanDojo's Lean4Repl.lean."""
    text = source.replace("\r\n", "\n")
    for old, new, count in REPLACEMENTS:
        found = text.count(old)
        if found != count:
            raise ReplPatchError(
                f"expected {count} occurrence(s) of {old.splitlines()[0]!r} in Lean4Repl.lean, found {found}; "
                "the REPL of this traced repository is not the one Exp70 was written for")
        text = text.replace(old, new)
    for word in FORBIDDEN_AFTER:
        if word in text:
            raise ReplPatchError(f"the patched REPL still mentions {word!r}")
    return text


def changed_lines(source: str, patched: str) -> dict[str, int]:
    """How many lines the patch removed and added (for the receipt)."""
    import difflib
    removed = added = 0
    for line in difflib.unified_diff(source.splitlines(), patched.splitlines(), lineterm="", n=0):
        if line.startswith("-") and not line.startswith("---"):
            removed += 1
        elif line.startswith("+") and not line.startswith("+++"):
            added += 1
    return {"removed": removed, "added": added}
