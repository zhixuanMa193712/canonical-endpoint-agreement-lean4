"""Preflight for Exp67: the strict unit tests and a pilot on spare roots.

1. The strict unit tests of Exp65 run the measurement worker (version 2, as in
   the Exp65 and Exp66 fix1 roots) on tests/StrictCases.lean under the core
   v4.27.0 toolchain, and the kernel tests of correction fix1 on
   tests/KernelCases.lean against kernel_cases_expected.json.
2. The pilot executes, in Lean, the candidates both models generated at the
   twenty pilot roots (Exp66 spare roots, which are in no sample). Because the
   pilot roots are outside every sample, the pilot reports how many candidates
   parse, run and succeed strictly, so that the prompt and the candidate rules
   can be checked before the formal generation is frozen.
"""
from __future__ import annotations

import argparse
import json
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

from experiment67_protocol import (
    ARTIFACT_ROOT, DEFAULT_JOBS, DEFAULT_LEAN_TIMEOUT, MODEL_ORDER, PACKAGE_ROOT, PROTOCOL_VERSION,
    assert_sealed, atomic_json_dump, file_sha256, read_json, read_jsonl, seal, strict_failure_reason,
    strict_success,
)
from run_exp67 import execute_all, paths, work_items

TESTS = PACKAGE_ROOT / "tests"


def run_strict_unit_tests(artifact_root: Path, spec_name: str = "strict_cases_expected.json",
                          out_name: str = "unit_tests") -> dict[str, Any]:
    """The Exp65 strict cases (or the fix1 kernel cases), run exactly as in the Exp65 preflight."""
    spec = read_json(TESTS / spec_name)
    source = TESTS / spec["source"]
    data = source.read_bytes()
    out_dir = artifact_root / "preflight" / out_name
    out_dir.mkdir(parents=True, exist_ok=True)
    lean_file = PACKAGE_ROOT / "Experiment65StrictWorker.lean"
    results, failures = [], []
    for case in spec["cases"]:
        anchor = case["anchor"].encode("utf-8")
        if data.count(anchor) != 1:
            raise ValueError(f"anchor must occur once: {case['name']}")
        start = data.index(anchor) + len(anchor)
        finish = start + len(case["tactic_text"].encode("utf-8"))
        if data[start:finish].decode("utf-8") != case["tactic_text"]:
            raise ValueError(f"tactic text not at anchor: {case['name']}")
        request = {"mode": "measure", "source": str(source), "targetPos": start,
                   "targetEndPos": finish, "output": str(out_dir / f"{case['name']}.json"),
                   "declName": case["decl"], "candidates": [c["tactic"] for c in case["candidates"]]}
        request_path = out_dir / f"{case['name']}.request.json"
        request_path.write_text(json.dumps(request), encoding="utf-8")
        proc = subprocess.run(["lean", "--run", str(lean_file), str(request_path)], cwd=TESTS,
                              text=True, capture_output=True, timeout=1800)
        if proc.returncode != 0:
            failures.append({"case": case["name"], "check": "process", "stderr": proc.stderr[-4000:]})
            continue
        raw = read_json(request["output"])
        checks = []

        def check(label: str, observed: Any, expected: Any) -> None:
            checks.append({"check": label, "observed": observed, "expected": expected,
                           "ok": observed == expected})

        check("targetFound", raw.get("targetFound"), True)
        root = case["root"]
        for key in ("envBeforeAvailable", "declInEnvBefore", "declInCommandEnv"):
            if key in root:
                check(key, raw.get(key), root[key])
        if "theoremStart" in root:
            check("theoremStart", (raw.get("position") or {}).get("theoremStart"), root["theoremStart"])
        if "envMode" in root:
            check("envMode", raw["strictAuthored"]["envMode"], root["envMode"])
        if "authored_strict_success" in root:
            check("authored strict", strict_success(raw["authored"], raw["strictAuthored"]),
                  root["authored_strict_success"])
        if "authored_strict_failure_reason" in root:
            check("authored reason", strict_failure_reason(raw["authored"], raw["strictAuthored"]),
                  root["authored_strict_failure_reason"])
        for expected, lenient, audit, strict in zip(case["candidates"], raw["candidates"],
                                                     raw["auditCandidates"], raw["strictCandidates"]):
            t = expected["tactic"]
            if "lenient_executable" in expected:
                check(f"{t}: lenient", lenient["executable"], expected["lenient_executable"])
            if "audit_self_reference" in expected:
                check(f"{t}: audit self", audit.get("selfReference"), expected["audit_self_reference"])
            if "audit_has_messages" in expected:
                check(f"{t}: audit messages", bool(audit.get("messages")), expected["audit_has_messages"])
            if "audit_error_messages_positive" in expected:
                check(f"{t}: audit errors", (audit.get("errorMessages") or 0) > 0,
                      expected["audit_error_messages_positive"])
            if "strict_success" in expected:
                check(f"{t}: strict", strict_success(lenient, strict), expected["strict_success"])
            if "strict_failure_reason" in expected:
                check(f"{t}: reason", strict_failure_reason(lenient, strict), expected["strict_failure_reason"])
            if "strict_goal_count" in expected:
                check(f"{t}: goals", strict.get("goalCount"), expected["strict_goal_count"])
            if "strict_new_constants_nonempty" in expected:
                check(f"{t}: new constants", bool(strict.get("newConstants")),
                      expected["strict_new_constants_nonempty"])
            same = (lenient.get("afterText"), lenient.get("afterStruct"), lenient["executable"]) == (
                audit.get("afterText"), audit.get("afterStruct"), audit.get("threw") is False)
            check(f"{t}: audit equals lenient", same, True)
        bad = [c for c in checks if not c["ok"]]
        failures.extend({"case": case["name"], **c} for c in bad)
        results.append({"case": case["name"], "checks": len(checks), "failed": len(bad)})
    return {"cases": results, "failures": failures, "passed": not failures,
            "source_sha256": file_sha256(source),
            "expected_sha256": file_sha256(TESTS / spec_name)}


def pilot_summary(base: Path, items: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for model in MODEL_ORDER:
        mine = [it for it in items if it["model"] == model]
        c = Counter()
        for it in mine:
            p = paths(base, it)["rows"]
            if not p.is_file():
                continue
            row = read_json(p)
            c["rows"] += 1
            c["worker_ok"] += int(row.get("worker_ok") is True)
            for b in row.get("branches", []):
                c["candidates"] += 1
                c["parse_failure"] += int(b["lenient"].get("failure_category") == "parse")
                c["lenient_executable"] += int(b["lenient"]["executable"])
                c["strict_success"] += int(b["strict_success"])
                c["strict_success_changed_struct"] += int(b["strict_changed"]["struct"])
        out[model] = {"chunks": len(mine), "roots": len({it["entry"]["root_id"] for it in mine}), **c}
    return out


def preflight(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    value: dict[str, Any] = {"version": 1, "protocol_version": PROTOCOL_VERSION,
                             "measurement_worker_sha256": file_sha256(PACKAGE_ROOT / "Experiment65StrictWorker.lean")}
    value["strict_unit_tests"] = run_strict_unit_tests(root)
    print(json.dumps({"strict_unit_tests_passed": value["strict_unit_tests"]["passed"],
                      "failures": value["strict_unit_tests"]["failures"][:10]}, indent=2), flush=True)
    value["kernel_tests"] = run_strict_unit_tests(root, "kernel_cases_expected.json", "kernel_tests")
    print(json.dumps({"kernel_tests_passed": value["kernel_tests"]["passed"],
                      "failures": value["kernel_tests"]["failures"][:10]}, indent=2), flush=True)
    if not args.unit_tests_only:
        receipt = read_json(root / "candidates/pilot_receipt.json")
        assert_sealed(receipt, "pilot candidates receipt")
        if file_sha256(root / "candidates/pilot.jsonl") != receipt["candidates_sha256"]:
            raise ValueError("pilot candidates changed after they were built")
        entries = read_jsonl(root / "inputs/pilot.jsonl")
        items = work_items(entries, read_jsonl(root / "candidates/pilot.jsonl"))
        mapping = read_json(root / "environment/checkout_map.json")["repositories"]
        base = root / "preflight/pilot"
        value["pilot_execution"] = execute_all(root, base, "preflight-pilot", items, mapping, args.jobs,
                                               args.lean_timeout, "preflight.log")
        value["pilot"] = pilot_summary(base, items)
        value["pilot_candidates_receipt_sha256"] = file_sha256(root / "candidates/pilot_receipt.json")
        print(json.dumps(value["pilot"], indent=2), flush=True)
    pilot = value.get("pilot", {})
    value["gates"] = {
        "strict_unit_tests_passed": value["strict_unit_tests"]["passed"] is True,
        "kernel_tests_passed": value["kernel_tests"]["passed"] is True,
        "pilot_complete": bool(pilot) and all(m["rows"] == m["chunks"] == m["worker_ok"] and m["chunks"] > 0
                                              for m in pilot.values()),
    }
    value["preflight_passed"] = all(value["gates"].values())
    name = "preflight_unit_tests.json" if args.unit_tests_only else "preflight.json"
    atomic_json_dump(seal(value), root / "preflight" / name)
    print(json.dumps({"gates": value["gates"], "preflight_passed": value["preflight_passed"]}, indent=2))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--jobs", type=int, default=DEFAULT_JOBS)
    parser.add_argument("--lean-timeout", type=int, default=DEFAULT_LEAN_TIMEOUT)
    parser.add_argument("--unit-tests-only", action="store_true")
    return parser.parse_args()


if __name__ == "__main__":
    arguments = parse_args()
    result = preflight(arguments)
    ok = ((result["gates"]["strict_unit_tests_passed"] and result["gates"]["kernel_tests_passed"])
          if arguments.unit_tests_only else result["preflight_passed"])
    raise SystemExit(0 if ok else 2)
