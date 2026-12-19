"""Preflight for Exp66: unit tests of both Lean programs and a pilot on spare roots.

1. The strict unit tests of Exp65 run the measurement worker (version 2, as in
   the Exp65 fix1 root) on tests/StrictCases.lean under the core v4.27.0
   toolchain. The kernel tests of correction fix1 run it in the same way on
   tests/KernelCases.lean against kernel_cases_expected.json.
2. The enumeration test runs the enumeration worker on
   tests/IntermediateCases.lean and checks its output, the step numbers and
   the pool rules against tests/intermediate_cases_expected.json.
3. The pilot executes the full panel at the spare roots (qualified steps that
   are not in the frame) of the first four case-series and twelve strict-frame
   repositories that have one. It reports only whether every row was written
   and evaluable; no outcome of a candidate is printed or summarized.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from experiment66_protocol import (
    ARTIFACT_ROOT, DEFAULT_LEAN_TIMEOUT, ENUMERATE_FILE_NAME, FRAMES, PACKAGE_ROOT, PILOT_REPOSITORIES,
    PROTOCOL_VERSION, assert_sealed, atomic_json_dump, file_sha256, read_json, safe_slug, seal,
    strict_failure_reason, strict_success,
)
from build_exp66_pool import pool_from_file
from qualify_exp66 import run_worker, worker_input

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


def enumeration_view(value: dict[str, Any]) -> dict[str, Any]:
    """The enumeration output without the absolute source path."""
    return {k: v for k, v in value.items() if k != "source"}


def pool_view(value: dict[str, Any], source: bytes) -> tuple[list[list[Any]], dict[str, int]]:
    counts: Counter = Counter()
    entries = pool_from_file("test/IntermediateCases", "strict_frame", "test", "IntermediateCases.lean",
                             "test", source, value, set(), counts)
    rows = [[e["decl_name"], e["target_pos"], e["target_end_pos"], e["step"], e["stratum"], e["authored_tactic"]]
            for e in entries]
    return rows, dict(sorted(counts.items()))


def run_enumeration_test(artifact_root: Path) -> dict[str, Any]:
    spec = read_json(TESTS / "intermediate_cases_expected.json")
    source = TESTS / spec["source"]
    out_dir = artifact_root / "preflight/enumeration_test"
    out_dir.mkdir(parents=True, exist_ok=True)
    output = out_dir / "IntermediateCases.json"
    request = out_dir / "request.json"
    request.write_text(json.dumps({"source": str(source), "output": str(output)}), encoding="utf-8")
    proc = subprocess.run(["lean", "--run", str(PACKAGE_ROOT / ENUMERATE_FILE_NAME), str(request)],
                          cwd=TESTS, text=True, capture_output=True, timeout=1800)
    if proc.returncode != 0 or not output.is_file():
        return {"passed": False, "failure": "process", "stderr": proc.stderr[-4000:]}
    value = read_json(output)
    rows, counts = pool_view(value, source.read_bytes())
    checks = {
        "enumeration_output": enumeration_view(value) == spec["enumeration"],
        "pool_steps": rows == spec["pool"],
        "pool_counts": counts == spec["counts"],
    }
    return {"passed": all(checks.values()), "checks": checks, "observed_pool": rows,
            "observed_counts": counts, "source_sha256": file_sha256(source),
            "expected_sha256": file_sha256(TESTS / "intermediate_cases_expected.json")}


def pilot_roots(root: Path) -> list[dict[str, Any]]:
    spares = read_json(root / "frame/spares.json")
    repositories = sorted(read_json(root / "frame/repositories.json"),
                          key=lambda r: (FRAMES.index(r["frame"]), r["slug"]))
    by_slug = {s["slug"]: s for s in spares}
    chosen, quota = [], dict(PILOT_REPOSITORIES)
    for repo in repositories:
        if repo["slug"] in by_slug and quota[repo["frame"]] > 0:
            quota[repo["frame"]] -= 1
            chosen.append(by_slug[repo["slug"]])
    return chosen


def run_pilot(root: Path, jobs: int, timeout: int) -> dict[str, Any]:
    mapping = read_json(root / "environment/checkout_map.json")["repositories"]
    chosen = pilot_roots(root)
    pilot_root = root / "preflight/pilot"

    def one(spare: dict[str, Any]) -> dict[str, Any]:
        tail = Path(spare["frame"]) / safe_slug(spare["slug"]) / f"{spare['rid']}.json"
        inp = worker_input(root, spare, mapping[spare["slug"]], "preflight-pilot", spare["candidates"])
        started = time.monotonic()
        row = run_worker(inp, pilot_root / "inputs" / tail, pilot_root / "rows" / tail,
                         root / "generated", timeout)
        return {"root_id": spare["root_id"], "slug": spare["slug"],
                "row_written": (pilot_root / "rows" / tail).is_file(),
                "worker_ok": row.get("worker_ok"), "complete": row.get("complete_candidate_order"),
                "seconds": round(time.monotonic() - started, 1)}

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        rows = list(pool.map(one, chosen))
    return {"roots": len(rows), "rows_written": sum(r["row_written"] for r in rows),
            "worker_ok": sum(r["worker_ok"] is True for r in rows),
            "complete_panels": sum(r["complete"] is True for r in rows),
            "max_seconds": max((r["seconds"] for r in rows), default=0),
            "rows": rows, "candidate_outcomes_reported": False}


def preflight(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    value: dict[str, Any] = {"version": 1, "protocol_version": PROTOCOL_VERSION,
                             "measurement_worker_sha256": file_sha256(PACKAGE_ROOT / "Experiment65StrictWorker.lean"),
                             "enumeration_worker_sha256": file_sha256(PACKAGE_ROOT / ENUMERATE_FILE_NAME)}
    value["strict_unit_tests"] = run_strict_unit_tests(root)
    print(json.dumps({"strict_unit_tests_passed": value["strict_unit_tests"]["passed"],
                      "failures": value["strict_unit_tests"]["failures"][:10]}, indent=2), flush=True)
    value["kernel_tests"] = run_strict_unit_tests(root, "kernel_cases_expected.json", "kernel_tests")
    print(json.dumps({"kernel_tests_passed": value["kernel_tests"]["passed"],
                      "failures": value["kernel_tests"]["failures"][:10]}, indent=2), flush=True)
    value["enumeration_test"] = run_enumeration_test(root)
    print(json.dumps({"enumeration_test_passed": value["enumeration_test"]["passed"],
                      "checks": value["enumeration_test"].get("checks")}, indent=2), flush=True)
    if not args.unit_tests_only:
        receipt = read_json(root / "frame/frame_receipt.json")
        assert_sealed(receipt, "frame receipt")
        value["pilot"] = run_pilot(root, args.jobs, args.lean_timeout)
        print(json.dumps({k: value["pilot"][k] for k in ("roots", "rows_written", "worker_ok",
                                                         "complete_panels", "max_seconds")}), flush=True)
    pilot = value.get("pilot", {})
    value["gates"] = {
        "strict_unit_tests_passed": value["strict_unit_tests"]["passed"] is True,
        "kernel_tests_passed": value["kernel_tests"]["passed"] is True,
        "enumeration_test_passed": value["enumeration_test"]["passed"] is True,
        "pilot_complete": (pilot.get("roots", 0) > 0
                           and pilot.get("rows_written") == pilot.get("worker_ok")
                           == pilot.get("complete_panels") == pilot.get("roots")),
    }
    value["preflight_passed"] = all(value["gates"].values())
    name = "preflight_unit_tests.json" if args.unit_tests_only else "preflight.json"
    atomic_json_dump(seal(value), root / "preflight" / name)
    print(json.dumps({"gates": value["gates"], "preflight_passed": value["preflight_passed"]}, indent=2))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--jobs", type=int, default=12)
    parser.add_argument("--lean-timeout", type=int, default=DEFAULT_LEAN_TIMEOUT)
    parser.add_argument("--unit-tests-only", action="store_true")
    return parser.parse_args()


if __name__ == "__main__":
    arguments = parse_args()
    result = preflight(arguments)
    if arguments.unit_tests_only:
        ok = (result["gates"]["strict_unit_tests_passed"] and result["gates"]["kernel_tests_passed"]
              and result["gates"]["enumeration_test_passed"])
        raise SystemExit(0 if ok else 2)
    raise SystemExit(0 if result["preflight_passed"] else 2)
