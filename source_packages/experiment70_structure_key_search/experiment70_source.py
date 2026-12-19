"""Write a found proof back into its source file and read Lean's verdict.

The LeanDojo benchmark gives each theorem's declaration range: start and end as
(line, column), 1-based, columns in characters, the end exclusive. Inside that
range the proof starts at the first ``:=`` at bracket depth 0 that is followed
by ``by``; comments and string literals are skipped. Everything from there to
the end of the declaration is replaced by ``:= by`` and the tactics, one per
line, indented by two spaces. A tactic that spans several lines keeps the
indentation of its later lines relative to its first line, as LeanDojo
records it. A declaration whose body is not a ``by`` block is reported as
such and not compiled.

The modified file is compiled by itself with ``lake env lean`` from the root of
the traced mathlib4 checkout, followed by ``#print axioms`` for the theorem.
"""
from __future__ import annotations

import re
from typing import Sequence

OPEN, CLOSE = "([{⟨", ")]}⟩"
IDENT_RE = re.compile(r"[A-Za-z_Ͱ-Ͽἀ-῿\U0001d49c-\U0001d59f][A-Za-z0-9_'!?Ͱ-Ͽ₀-ₜἀ-῿]*")


class ProofLocationError(ValueError):
    pass


def offset(text: str, line: int, column: int) -> int:
    """Character offset of a 1-based (line, column)."""
    lines = text.split("\n")
    if not 1 <= line <= len(lines):
        raise ProofLocationError(f"line {line} outside the file")
    return sum(len(x) + 1 for x in lines[:line - 1]) + column - 1


def _skip_block_comment(text: str, i: int) -> int:
    depth, i = 1, i + 2
    while i < len(text) and depth:
        if text.startswith("/-", i):
            depth, i = depth + 1, i + 2
        elif text.startswith("-/", i):
            depth, i = depth - 1, i + 2
        else:
            i += 1
    return i


def _identifier_char(c: str) -> bool:
    return c.isalnum() or c in "_'!?"


def locate_proof(text: str, start: Sequence[int], end: Sequence[int]) -> tuple[int, int]:
    """(offset of the ``:=`` that opens the ``by`` proof, offset of the declaration end)."""
    begin, finish = offset(text, *start), offset(text, *end)
    if not 0 <= begin < finish <= len(text):
        raise ProofLocationError("declaration range outside the file")
    depth, i = 0, begin
    while i < finish:
        c = text[i]
        if text.startswith("--", i):
            newline = text.find("\n", i)
            i = finish if newline < 0 else newline
            continue
        if text.startswith("/-", i):
            i = _skip_block_comment(text, i)
            continue
        if c == '"':
            i += 1
            while i < finish and text[i] != '"':
                i += 2 if text[i] == "\\" else 1
            i += 1
            continue
        if c in OPEN:
            depth += 1
        elif c in CLOSE:
            depth = max(0, depth - 1)
        elif depth == 0 and text.startswith(":=", i):
            j = i + 2
            while j < finish and text[j] in " \t\n":
                j += 1
            if text.startswith("by", j) and (j + 2 >= len(text) or not _identifier_char(text[j + 2])):
                return i, finish
            raise ProofLocationError("the body of the declaration is not a by block")
        i += 1
    raise ProofLocationError("no := found at bracket depth 0")


def render_tactics(tactics: Sequence[str], indent: str = "  ") -> str:
    lines: list[str] = []
    for tactic in tactics:
        parts = tactic.replace("\r\n", "\n").split("\n")
        lines.append(indent + parts[0].strip())
        lines.extend(indent + part.rstrip() if part.strip() else "" for part in parts[1:])
    return "\n".join(lines)


def lean_name(full_name: str) -> str | None:
    """The name as Lean source; None for a private name, which cannot be written."""
    if full_name.startswith("_private."):
        return None
    parts = full_name.split(".")
    return ".".join(p if IDENT_RE.fullmatch(p) else f"«{p}»" for p in parts)


def replace_proof(text: str, start: Sequence[int], end: Sequence[int], tactics: Sequence[str],
                  full_name: str) -> str:
    proof_start, finish = locate_proof(text, start, end)
    body = ":= by\n" + render_tactics(tactics)
    new = text[:proof_start] + body + text[finish:]
    name = lean_name(full_name)
    if name is not None:
        new = new.rstrip("\n") + f"\n\n#print axioms {name}\n"
    return new


AXIOMS_RE = re.compile(r"'(?P<name>[^']*(?:'[^']*)*)' (?:depends on axioms: \[(?P<axioms>[^\]]*)\]|does not depend on any axioms)")


def lean_verdict(returncode: int | None, output: str, full_name: str) -> dict[str, object]:
    """Compile verdict: no error, no sorry, and the theorem's axioms without sorryAx."""
    errors = [line for line in output.splitlines() if ": error" in line or line.startswith("error:")]
    sorry_warnings = [line for line in output.splitlines() if "declaration uses 'sorry'" in line]
    private = lean_name(full_name) is None
    axioms_lines = [m.group(0) for m in AXIOMS_RE.finditer(output)]
    uses_sorry_axiom = any("sorryAx" in line for line in axioms_lines)
    axioms_ok = (not private) and bool(axioms_lines) and not uses_sorry_axiom
    ok = (returncode == 0 and not errors and not sorry_warnings and (axioms_ok or private))
    return {"compiled": returncode == 0 and not errors, "errors": len(errors), "sorry_warnings": len(sorry_warnings),
            "axioms_checked": not private, "axioms_found": bool(axioms_lines), "uses_sorry_axiom": uses_sorry_axiom,
            "verified": ok, "first_errors": errors[:5]}
