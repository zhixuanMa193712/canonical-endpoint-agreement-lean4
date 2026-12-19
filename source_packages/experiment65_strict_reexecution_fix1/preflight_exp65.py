"""Preflight for Exp65: unit tests, header checks, and a 16-root pilot.

1. Unit tests run the Lean worker on tests/StrictCases.lean under the core
   v4.27.0 toolchain and check the cases listed in strict_cases_expected.json
   (self-reference, sorry, errors that do not throw, kernel rejection, a
   dangling metavariable, a command-local constant, generated constants).
   The kernel tests of correction fix1 run it in the same way on
   tests/KernelCases.lean against kernel_cases_expected.json: valid closing
   proofs that version 1 rejected are accepted, and invalid ones are still
   rejected.
2. Header checks import the header of every sampled source file in its
   prepared project, so a missing build is found before the formal run.
3. The pilot executes 16 roots into preflight/pilot (one root from each of 16
   repositories) and reports only operational completeness and the lenient
   reproduction. Strict outcomes of the pilot are not printed or summarized.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from experiment65_protocol import (
    ARTIFACT_ROOT, PACKAGE_ROOT, PROTOCOL_VERSION, atomic_json_dump, file_sha256, read_json,
    read_jsonl, safe_slug, seal, strict_failure_reason, strict_success,
)
from experiment65_worker import materialize_lean
from compare_exp65_reference import compare_root

TESTS = PACKAGE_ROOT / "tests"


def run_unit_tests(artifact_root: Path, spec_name: str = "strict_cases_expected.json",
                   out_name: str = "unit_tests") -> dict[str, Any]:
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
        started = time.monotonic()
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
        results.append({"case": case["name"], "checks": len(checks), "failed": len(bad),
                        "seconds": round(time.monotonic() - started, 1)})
    return {"cases": results, "failures": failures, "passed": not failures,
            "source_sha256": file_sha256(source),
            "expected_sha256": file_sha256(TESTS / spec_name)}


def header_check(project: Path, lean_file: Path, source: Path, out: Path) -> dict[str, Any]:
    request = {"mode": "header", "source": str(source), "targetPos": 0, "targetEndPos": 0,
               "output": str(out), "declName": "", "candidates": []}
    req_path = out.with_suffix(".request.json")
    req_path.parent.mkdir(parents=True, exist_ok=True)
    req_path.write_text(json.dumps(request), encoding="utf-8")
    try:
        proc = subprocess.run(["lake", "env", "lean", "--run", str(lean_file), str(req_path)],
                              cwd=project, text=True, capture_output=True, timeout=1800)
    except subprocess.TimeoutExpired:
        return {"header_ok": False, "reason": "timeout"}
    if proc.returncode != 0 or not out.is_file():
        return {"header_ok": False, "reason": "process", "stderr": proc.stderr[-2000:]}
    value = read_json(out)
    return {"header_ok": value.get("headerOk") is True, "messages": value.get("messages", [])[:5]}


def run_header_checks(artifact_root: Path, jobs: int) -> dict[str, Any]:
    roots = read_json(artifact_root / "frame/roots.json")
    mapping = read_json(artifact_root / "environment/checkout_map.json")["repositories"]
    lean_file = materialize_lean(artifact_root / "generated")
    files = sorted({(r["slug"], r["file_path"]) for r in roots})
    out_dir = artifact_root / "preflight/headers"

    def one(item: tuple[str, str]) -> dict[str, Any]:
        slug, path = item
        if slug not in mapping:
            return {"slug": slug, "file_path": path, "header_ok": False, "reason": "repository not prepared"}
        project = Path(mapping[slug])
        out = out_dir / safe_slug(slug) / (path.replace("/", "__") + ".json")
        return {"slug": slug, "file_path": path, **header_check(project, lean_file, project / path, out)}

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        rows = list(pool.map(one, files))
    bad = [r for r in rows if not r["header_ok"]]
    return {"files": len(rows), "header_ok": len(rows) - len(bad), "failed": bad,
            "roots_in_failed_files": sum(1 for r in roots
                                         if (r["slug"], r["file_path"]) in {(b["slug"], b["file_path"]) for b in bad})}


def pilot_roots(roots: list[dict[str, Any]], count: int = 16) -> list[dict[str, Any]]:
    """The first root, in frame order, of the first four case-series and twelve strict repositories."""
    chosen, seen = [], set()
    quota = {"case_series": 4, "strict_frame": count - 4}
    for root in roots:
        if root["slug"] in seen or quota[root["frame"]] == 0:
            continue
        seen.add(root["slug"])
        quota[root["frame"]] -= 1
        chosen.append(root)
    return chosen


def run_pilot(artifact_root: Path, jobs: int, timeout: int) -> dict[str, Any]:
    roots = read_json(artifact_root / "frame/roots.json")
    refs = {r["frame_index"]: r for r in read_jsonl(artifact_root / "frame/reference.jsonl")}
    mapping = read_json(artifact_root / "environment/checkout_map.json")["repositories"]
    pilot_root = artifact_root / "preflight/pilot"
    chosen = [r for r in pilot_roots(roots) if r["slug"] in mapping]

    def one(root: dict[str, Any]) -> dict[str, Any]:
        inp = dict(root, artifact_root=str(pilot_root), project=mapping[root["slug"]],
                   config_sha256="preflight-pilot")
        ip = pilot_root / "inputs" / f"{root['rid']}.json"
        atomic_json_dump(inp, ip)
        op = pilot_root / "rows" / f"{root['rid']}.json"
        started = time.monotonic()
        proc = subprocess.run([sys.executable, str(PACKAGE_ROOT / "experiment65_worker.py"),
                               "--input", str(ip), "--output", str(op),
                               "--generated-dir", str(artifact_root / "generated"),
                               "--timeout", str(timeout)], text=True, capture_output=True,
                              timeout=timeout + 300)
        if proc.returncode != 0 or not op.is_file():
            return {"root_id": root["root_id"], "row_written": False, "stderr": proc.stderr[-2000:]}
        row = read_json(op)
        diffs = compare_root(row, refs[root["frame_index"]])
        return {"root_id": root["root_id"], "slug": root["slug"], "row_written": True,
                "worker_ok": row.get("worker_ok"), "lenient_differences": diffs,
                "audit_matches_lenient_all": row.get("audit_matches_lenient_all"),
                "seconds": round(time.monotonic() - started, 1)}

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        rows = list(pool.map(one, chosen))
    return {"roots": len(rows), "rows_written": sum(r["row_written"] for r in rows),
            "lenient_exact": sum(r["row_written"] and not r["lenient_differences"] for r in rows),
            "audit_equal": sum(bool(r.get("audit_matches_lenient_all")) for r in rows),
            "max_seconds": max((r.get("seconds", 0) for r in rows), default=0),
            "rows": rows, "strict_outcomes_reported": False}


def preflight(args: argparse.Namespace) -> dict[str, Any]:
    artifact_root = Path(args.artifact_root).resolve()
    value: dict[str, Any] = {"version": 1, "protocol_version": PROTOCOL_VERSION,
                             "lean_worker_sha256": file_sha256(PACKAGE_ROOT / "Experiment65StrictWorker.lean")}
    if not args.skip_unit_tests:
        value["unit_tests"] = run_unit_tests(artifact_root)
        print(json.dumps({"unit_tests_passed": value["unit_tests"]["passed"],
                          "failures": value["unit_tests"]["failures"][:10]}, indent=2), flush=True)
        value["kernel_tests"] = run_unit_tests(artifact_root, "kernel_cases_expected.json", "kernel_tests")
        print(json.dumps({"kernel_tests_passed": value["kernel_tests"]["passed"],
                          "failures": value["kernel_tests"]["failures"][:10]}, indent=2), flush=True)
    if not args.unit_tests_only:
        value["headers"] = run_header_checks(artifact_root, args.jobs)
        print(json.dumps({k: value["headers"][k] for k in ("files", "header_ok", "roots_in_failed_files")}),
              flush=True)
        value["pilot"] = run_pilot(artifact_root, args.jobs, args.lean_timeout)
        print(json.dumps({k: value["pilot"][k] for k in ("roots", "rows_written", "lenient_exact",
                                                         "audit_equal", "max_seconds")}), flush=True)
    value["gates"] = {
        "unit_tests_passed": value.get("unit_tests", {}).get("passed") is True,
        "kernel_tests_passed": value.get("kernel_tests", {}).get("passed") is True,
        "pilot_complete": value.get("pilot", {}).get("rows_written") == value.get("pilot", {}).get("roots", -1) == 16,
        "pilot_lenient_exact": value.get("pilot", {}).get("lenient_exact") == 16,
    }
    value["preflight_passed"] = all(value["gates"].values())
    name = "preflight_unit_tests.json" if args.unit_tests_only else "preflight.json"
    atomic_json_dump(seal(value), artifact_root / "preflight" / name)
    print(json.dumps({"gates": value["gates"], "preflight_passed": value["preflight_passed"]}, indent=2))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--jobs", type=int, default=12)
    parser.add_argument("--lean-timeout", type=int, default=1800)
    parser.add_argument("--unit-tests-only", action="store_true")
    parser.add_argument("--skip-unit-tests", action="store_true")
    return parser.parse_args()


if __name__ == "__main__":
    arguments = parse_args()
    result = preflight(arguments)
    if arguments.unit_tests_only:
        raise SystemExit(0 if result["gates"]["unit_tests_passed"] and result["gates"]["kernel_tests_passed"]
                         else 2)
    raise SystemExit(0 if result["preflight_passed"] else 2)
