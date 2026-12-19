"""Build the Exp70 REPL next to the traced mathlib4 checkout, and test it. Minutes; no search runs.

1. The file ``Lean4Repl.lean`` of the traced checkout is read and patched
   (experiment70_repl_patch.py). The checkout itself is not changed.
2. ``Exp70Structure.lean`` and the patched ``Exp70Repl.lean`` are compiled with
   the toolchain of the checkout (``lake env lean``) into ``$EXP70_ROOT/repl/lib``.
   Searches find them through ``LEAN_PATH``.
3. Three self-tests run with that Lean, all on core Lean only.
   - Structure cases: tests/StructureCases.lean compares the structure key with
     the reference encoder of Exp65 to Exp69 on 35 recorded states.
   - REPL equivalence: the same 18 requests are sent to LeanDojo's REPL and to
     the Exp70 REPL on a toy theorem; every answer must agree in state id, tactic
     state and error, and the Exp70 answers must carry structure keys.
   - Limits: on both REPLs, states are built with a very deep and a very large
     expression. Within the limits of the encoder the Exp70 REPL must return a
     key; beyond them it must report an error in place of the key, answer
     everything else as LeanDojo's REPL does, and go on working.
4. A sealed receipt records the sources, the built files and the test results.
   The freeze, the runner and the analysis check the built files against it.

The receipt is written only if all self-tests pass, and it is never
overwritten. If it exists, the command verifies the build and stops.
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from experiment70_protocol import (
    ARTIFACT_ROOT, LEAN_VERSION_MARK, MATHLIB_REPO, PACKAGE_ROOT, PROTOCOL_VERSION, REPL_BUILD_TIMEOUT_SECONDS,
    REPL_SCHEMA, STRUCTURE_KEY_PREFIX, VERSION, atomic_json_dump, file_sha256, repl_paths, seal, validate_repl,
)
from experiment70_repl_patch import REFERENCE_REPL_SHA256, changed_lines, patch_repl, sha256_text

RECORD_MARK = "EXP70REC "
REPL_MARK = "REPL>"

# Pairs of recorded states of tests/StructureCases.lean and how their keys must relate.
SAME_STRUCTURE = (("names/h", "names/x"), ("names/h", "names/inaccessible"), ("route/rw", "route/simp_only"),
                  ("binder/n", "binder/m"), ("large/a", "large/renamed"), ("mdata/plain", "mdata/show"))
DIFFERENT_STRUCTURE = (("binding/have", "binding/let"), ("numeral/ofnat", "numeral/raw"),
                       ("route/rw", "route/subst"), ("goals/two", "goals/two_rotated"),
                       ("goals/two", "goals/one_left"), ("mvars/three", "mvars/assigned"),
                       ("binder/n", "binder/implicit"), ("large/a", "large/one_leaf_differs"),
                       ("instance/hypothesis", "instance/bracket"))
SAME_TEXT = (("numeral/ofnat", "numeral/raw"), ("mdata/plain", "mdata/show"))
DIFFERENT_TEXT = (("names/h", "names/x"), ("names/h", "names/inaccessible"))
MINIMUM_RECORDS = 35

# Answers of the toy REPL session by position (0 is the initial state) and how they must relate.
# Answer 17 is ``show`` on the goal of answer 10: the text is the same, but the new goal is a
# synthetic opaque metavariable where the old one was natural, and the structure key records that.
REPL_SAME_STRUCTURE = ((1, 2), (1, 3), (10, 18))
REPL_DIFFERENT_STRUCTURE = ((12, 13), (0, 1), (5, 10), (10, 17))
REPL_DIFFERENT_TEXT = ((1, 2), (1, 3), (2, 3))
REPL_SAME_TEXT = ((10, 17), (10, 18))
REPL_ERRORS = (4, 11, 16)
REPL_FINISHED = (7, 14, 15)

# Answers of the limits session (tests/repl_limit_requests.jsonl): with a key, and without one.
LIMIT_KEYS = (0, 1, 3, 5)
LIMIT_ERRORS = ((2, "nested deeper"), (4, "expression nodes"))
LIMIT_FINISHED = 6


def lean_environment(lib: Path) -> dict[str, str]:
    env = dict(os.environ)
    old = env.get("LEAN_PATH")
    env["LEAN_PATH"] = str(lib) + (os.pathsep + old if old else "")
    return env


def run(command: list[str], cwd: Path, env: dict[str, str], stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=cwd, env=env, input=stdin, capture_output=True, text=True,
                          timeout=REPL_BUILD_TIMEOUT_SECONDS)


def compile_module(repo: Path, src: Path, lib: Path, name: str) -> None:
    lib.mkdir(parents=True, exist_ok=True)
    proc = run(["lake", "env", "lean", f"--root={src}", "-o", str(lib / f"{name}.olean"), str(src / f"{name}.lean")],
               repo, lean_environment(lib))
    if proc.returncode != 0 or not (lib / f"{name}.olean").is_file():
        raise RuntimeError(f"compiling {name}.lean failed (rc={proc.returncode}):\n{(proc.stdout + proc.stderr)[-4000:]}")


def structure_selftest(repo: Path, lib: Path) -> dict[str, Any]:
    proc = run(["lake", "env", "lean", str(PACKAGE_ROOT / "tests/StructureCases.lean")], repo, lean_environment(lib))
    rows = [json.loads(line[len(RECORD_MARK):]) for line in proc.stdout.splitlines() if line.startswith(RECORD_MARK)]
    by_label = {row["label"]: row for row in rows}
    problems: list[str] = []
    if proc.returncode != 0:
        problems.append(f"lean exited with {proc.returncode}: {(proc.stdout + proc.stderr)[-1500:]}")
    if len(rows) < MINIMUM_RECORDS or len(by_label) != len(rows):
        problems.append(f"{len(rows)} records, {len(by_label)} labels")
    if not all(row["stable"] for row in rows):
        problems.append("a key changed when computed twice")
    if not all(row["unchanged"] for row in rows):
        problems.append("an encoder changed the metavariable context")
    if not all(str(row["key"]).startswith(STRUCTURE_KEY_PREFIX) for row in rows):
        problems.append("a key has the wrong form")
    # The key and the reference record must induce the same partition of the recorded states.
    by_reference: dict[str, list[str]] = collections.defaultdict(list)
    by_key: dict[str, list[str]] = collections.defaultdict(list)
    for row in rows:
        by_reference[row["reference"]].append(row["label"])
        by_key[row["key"]].append(row["label"])
    partition_equal = sorted(map(sorted, by_reference.values())) == sorted(map(sorted, by_key.values()))
    if not partition_equal:
        problems.append("the key and the reference record group the states differently")

    def relation(pairs: tuple[tuple[str, str], ...], field: str, equal: bool, name: str) -> None:
        for a, b in pairs:
            if a not in by_label or b not in by_label:
                problems.append(f"{name}: {a} or {b} missing")
            elif (by_label[a][field] == by_label[b][field]) != equal:
                problems.append(f"{name}: {a} and {b}")

    relation(SAME_STRUCTURE, "key", True, "expected the same structure")
    relation(DIFFERENT_STRUCTURE, "key", False, "expected different structure")
    relation(SAME_TEXT, "text", True, "expected the same text")
    relation(DIFFERENT_TEXT, "text", False, "expected different text")
    return {"records": len(rows), "distinct_keys": len(by_key), "distinct_reference_records": len(by_reference),
            "partition_equal": partition_equal, "problems": problems, "passed": not problems,
            "output_sha256": sha256_text(proc.stdout)}


def repl_session(repo: Path, lib: Path, selftest: Path, tactic: str, name: str = "ReplToy",
                 request_file: str = "repl_requests.jsonl") -> tuple[list[dict[str, Any]], str, int]:
    template = (PACKAGE_ROOT / f"tests/{name}.lean.template").read_text(encoding="utf-8")
    if template.count("REPL_TACTIC") != 1:
        raise ValueError(f"tests/{name}.lean.template must hold REPL_TACTIC once")
    path = selftest / f"{name}_{tactic}.lean"
    path.write_text(template.replace("REPL_TACTIC", tactic), encoding="utf-8")
    requests = (PACKAGE_ROOT / "tests" / request_file).read_text(encoding="utf-8")
    proc = run(["lake", "env", "lean", str(path)], repo, lean_environment(lib), stdin=requests.rstrip("\n") + "\nexit\n")
    answers = [json.loads(line[len(REPL_MARK):]) for line in proc.stdout.splitlines() if line.startswith(REPL_MARK)]
    return answers, proc.stdout + proc.stderr, proc.returncode


def repl_selftest(repo: Path, lib: Path, selftest: Path) -> dict[str, Any]:
    selftest.mkdir(parents=True, exist_ok=True)
    original, original_out, original_rc = repl_session(repo, lib, selftest, "lean_dojo_repl")
    exp70, exp70_out, exp70_rc = repl_session(repo, lib, selftest, "exp70_repl")
    requests = [line for line in (PACKAGE_ROOT / "tests/repl_requests.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()]
    problems: list[str] = []
    expected = len(requests) + 1
    if original_rc != 0 or exp70_rc != 0:
        problems.append(f"exit codes {original_rc} and {exp70_rc}: {original_out[-800:]} | {exp70_out[-800:]}")
    if len(original) != expected or len(exp70) != expected:
        problems.append(f"{len(original)} and {len(exp70)} answers for {expected} expected")
    project = lambda row: {k: row.get(k) for k in ("sid", "tacticState", "error")}  # noqa: E731
    agree = sum(project(a) == project(b) for a, b in zip(original, exp70))
    if agree != expected:
        problems.append(f"only {agree} of {expected} answers agree with LeanDojo's REPL")
    if any("structKey" in row for row in original):
        problems.append("the original REPL returned a structure key")
    if len(exp70) == expected:
        for i, row in enumerate(exp70):
            state = row.get("tacticState")
            has_state = state is not None and state != "no goals"
            key = row.get("structKey")
            if has_state != (isinstance(key, str) and key.startswith(STRUCTURE_KEY_PREFIX)):
                problems.append(f"answer {i}: structure key and tactic state do not match")
            if row.get("structError") is not None:
                problems.append(f"answer {i}: structure error {row['structError']}")
        for i in REPL_ERRORS:
            if exp70[i].get("error") is None:
                problems.append(f"answer {i} should be an error")
        for i in REPL_FINISHED:
            if exp70[i].get("tacticState") != "no goals":
                problems.append(f"answer {i} should finish the proof")
        for pairs, field, equal, name in ((REPL_SAME_STRUCTURE, "structKey", True, "same structure"),
                                          (REPL_DIFFERENT_STRUCTURE, "structKey", False, "different structure"),
                                          (REPL_SAME_TEXT, "tacticState", True, "same text"),
                                          (REPL_DIFFERENT_TEXT, "tacticState", False, "different text")):
            for a, b in pairs:
                if (exp70[a].get(field) == exp70[b].get(field)) != equal:
                    problems.append(f"answers {a} and {b}: expected {name}")
    return {"requests": len(requests), "answers": len(exp70), "answers_agreeing_with_lean_dojo_repl": agree,
            "structure_keys": sum(isinstance(row.get("structKey"), str) for row in exp70),
            "problems": problems, "passed": not problems,
            "original_output_sha256": sha256_text(original_out), "exp70_output_sha256": sha256_text(exp70_out)}


def limits_selftest(repo: Path, lib: Path, selftest: Path) -> dict[str, Any]:
    arguments = ("ReplLimits", "repl_limit_requests.jsonl")
    original, original_out, original_rc = repl_session(repo, lib, selftest, "lean_dojo_repl", *arguments)
    exp70, exp70_out, exp70_rc = repl_session(repo, lib, selftest, "exp70_repl", *arguments)
    requests = [line for line in (PACKAGE_ROOT / "tests" / arguments[1]).read_text(encoding="utf-8").splitlines()
                if line.strip()]
    problems: list[str] = []
    expected = len(requests) + 1
    if original_rc != 0 or exp70_rc != 0:
        problems.append(f"exit codes {original_rc} and {exp70_rc}: {original_out[-800:]} | {exp70_out[-800:]}")
    if len(original) != expected or len(exp70) != expected:
        problems.append(f"{len(original)} and {len(exp70)} answers for {expected} expected")
    project = lambda row: {k: row.get(k) for k in ("sid", "tacticState", "error")}  # noqa: E731
    agree = sum(project(a) == project(b) for a, b in zip(original, exp70))
    if agree != expected:
        problems.append(f"only {agree} of {expected} answers agree with LeanDojo's REPL")
    if len(exp70) == expected:
        if any(row.get("error") is not None for row in exp70):
            problems.append("a request of the limits session was refused")
        for i in LIMIT_KEYS:
            key = exp70[i].get("structKey")
            if not (isinstance(key, str) and key.startswith(STRUCTURE_KEY_PREFIX)) or exp70[i].get("structError") is not None:
                problems.append(f"answer {i} should carry a structure key")
        for i, words in LIMIT_ERRORS:
            if exp70[i].get("structKey") is not None or words not in str(exp70[i].get("structError")) \
                    or exp70[i].get("tacticState") in (None, "no goals"):
                problems.append(f"answer {i} should report '{words}' in place of the key")
        if exp70[LIMIT_FINISHED].get("tacticState") != "no goals":
            problems.append("the proof after the limits should finish")
    return {"requests": len(requests), "answers": len(exp70), "answers_agreeing_with_lean_dojo_repl": agree,
            "states_with_key": sum(isinstance(row.get("structKey"), str) for row in exp70),
            "states_beyond_the_limits": sum(row.get("structError") is not None for row in exp70),
            "largest_state_encoded_nodes": max([int(row.get("structVisited") or 0) for row in exp70] or [0]),
            "problems": problems, "passed": not problems,
            "original_output_sha256": sha256_text(original_out), "exp70_output_sha256": sha256_text(exp70_out)}


def build(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    paths = repl_paths(root)
    if paths["receipt"].exists():
        receipt = validate_repl(root)
        print(json.dumps({"already_built": True, "selftests_passed": receipt["selftests_passed"],
                          "receipt_sha256": file_sha256(paths["receipt"])}, indent=2))
        return receipt
    repo = Path(MATHLIB_REPO).expanduser().resolve()
    original_path = repo / "Lean4Repl.lean"
    if not original_path.is_file():
        raise FileNotFoundError(f"{original_path} not found; EXP70_MATHLIB_REPO must be the traced checkout of LeanDojo")
    version = run(["lake", "env", "lean", "--version"], repo, dict(os.environ))
    lean_version = (version.stdout or version.stderr).strip()[:300]
    if LEAN_VERSION_MARK not in lean_version:
        raise ValueError(f"lake env lean in {repo} is not Lean v{LEAN_VERSION_MARK}: {lean_version}")
    original = original_path.read_text(encoding="utf-8")
    patched = patch_repl(original)
    for directory in (paths["src"], paths["lib"], paths["selftest"]):
        if directory.exists():
            shutil.rmtree(directory)  # leftovers of a build that did not reach a receipt
        directory.mkdir(parents=True)
    shutil.copyfile(PACKAGE_ROOT / "lean/Exp70Structure.lean", paths["src"] / "Exp70Structure.lean")
    (paths["src"] / "Exp70Repl.lean").write_text(patched, encoding="utf-8")
    compile_module(repo, paths["src"], paths["lib"], "Exp70Structure")
    compile_module(repo, paths["src"], paths["lib"], "Exp70Repl")
    structure = structure_selftest(repo, paths["lib"])
    repl = repl_selftest(repo, paths["lib"], paths["selftest"])
    limits = limits_selftest(repo, paths["lib"], paths["selftest"])
    passed = structure["passed"] and repl["passed"] and limits["passed"]
    names = ("src/Exp70Structure.lean", "src/Exp70Repl.lean", "lib/Exp70Structure.olean", "lib/Exp70Repl.olean")
    value = seal({
        "schema": REPL_SCHEMA, "version": VERSION, "protocol_version": PROTOCOL_VERSION,
        "built_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "mathlib_repo": str(repo), "lean_version": lean_version,
        "original_repl_sha256": sha256_text(original),
        "original_repl_is_reference": sha256_text(original) == REFERENCE_REPL_SHA256,
        "reference_repl_sha256": REFERENCE_REPL_SHA256,
        "patch_lines": changed_lines(original, patched),
        "package_structure_source_sha256": file_sha256(PACKAGE_ROOT / "lean/Exp70Structure.lean"),
        "files": [{"path": name, "bytes": (paths["base"] / name).stat().st_size,
                   "sha256": file_sha256(paths["base"] / name)} for name in names],
        "selftests": {"structure_cases": structure, "repl_equivalence": repl, "limits": limits},
        "selftests_passed": passed,
    })
    if not passed:
        failed = paths["base"] / f"failed_{dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json"
        atomic_json_dump(value, failed)
        print(json.dumps({"selftests_passed": False, "structure_cases": structure["problems"],
                          "repl_equivalence": repl["problems"], "limits": limits["problems"],
                          "details": str(failed)}, indent=2, ensure_ascii=False))
        raise SystemExit(1)
    atomic_json_dump(value, paths["receipt"])
    print(json.dumps({
        "selftests_passed": True, "lean": lean_version, "original_repl_is_reference": value["original_repl_is_reference"],
        "patch_lines": value["patch_lines"],
        "structure_cases": {k: structure[k] for k in ("records", "distinct_keys", "partition_equal")},
        "repl_equivalence": {k: repl[k] for k in ("requests", "answers_agreeing_with_lean_dojo_repl", "structure_keys")},
        "limits": {k: limits[k] for k in ("requests", "answers_agreeing_with_lean_dojo_repl", "states_with_key",
                                           "states_beyond_the_limits", "largest_state_encoded_nodes")},
        "receipt_sha256": file_sha256(paths["receipt"]),
    }, indent=2))
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    try:
        build(parser.parse_args())
    except (RuntimeError, ValueError, FileNotFoundError) as error:
        print(f"EXP70 REPL BUILD FAILED: {error}", file=sys.stderr)
        raise SystemExit(1)
