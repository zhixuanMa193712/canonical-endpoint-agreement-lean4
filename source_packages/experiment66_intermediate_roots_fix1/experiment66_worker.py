"""Execute one Exp66 root in one fresh Lean process and write one sealed row.

The Lean program is the Exp65 measurement worker, unchanged: every branch runs
three times (lenient, lenient audit, strict). This wrapper is the Exp65 wrapper
with one difference: the pre-state is checked against the state recorded by the
enumeration pass instead of a LeanDojo trace. With an empty panel it replays
only the authored step; qualification uses it that way.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path
from typing import Any

from experiment66_protocol import (
    EXP65_LEAN_WORKER_SHA256, PACKAGE_ROOT, PROTOCOL_VERSION, ROW_SCHEMA, WORKER_VERSION,
    LEAN_FILE_NAME, atomic_json_dump, endpoint, file_sha256,
    implementation_group, json_sha256, normalize_text, read_json, seal,
    store_text, strict_failure_reason, strict_success, tactic_family, tactic_head,
    text_sha256,
)

LEAN_SOURCE_PATH = PACKAGE_ROOT / LEAN_FILE_NAME


def lean_source_sha256() -> str:
    return file_sha256(LEAN_SOURCE_PATH)


def materialize_lean(generated_dir: Path) -> Path:
    generated_dir.mkdir(parents=True, exist_ok=True)
    target = generated_dir / LEAN_FILE_NAME
    expected = lean_source_sha256()
    if expected != EXP65_LEAN_WORKER_SHA256:
        raise ValueError("the measurement worker is no longer the Exp65 worker")
    if target.exists():
        if file_sha256(target) != expected:
            raise ValueError(f"generated Lean worker differs from the package copy: {target}")
    else:
        tmp = target.with_suffix(".lean.tmp")
        tmp.write_bytes(LEAN_SOURCE_PATH.read_bytes())
        tmp.replace(target)
    return target


def run_lean(project: Path, lean_file: Path, request: dict[str, Any], request_path: Path,
             timeout: int, root: Path) -> tuple[dict[str, Any], float]:
    request_path.parent.mkdir(parents=True, exist_ok=True)
    request_path.write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
    cmd = ["lake", "env", "lean", "--run", str(lean_file), str(request_path)]
    started = time.monotonic()
    try:
        proc = subprocess.run(cmd, cwd=project, text=True, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=timeout)
        process = {
            "returncode": proc.returncode,
            "resource_limit_status": "normal_exit" if proc.returncode == 0 else "nonzero_exit",
            "stdout": store_text(root, "process_stdout", proc.stdout),
            "stderr": store_text(root, "process_stderr", proc.stderr),
            "stderr_tail": proc.stderr[-4000:],
        }
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        process = {
            "returncode": None, "timeout": True, "resource_limit_status": "timeout",
            "stdout": store_text(root, "process_stdout", out[-(1 << 20):]),
            "stderr": store_text(root, "process_stderr", err[-(1 << 20):]),
            "stderr_tail": err[-4000:],
        }
    return process, time.monotonic() - started


def compact_endpoint(root: Path, frame: str, raw_state: str, struct_state: str,
                     goal_count: int) -> dict[str, Any]:
    raw_ref = store_text(root, "endpoint_raw", raw_state)
    struct_ref = store_text(root, "endpoint_struct", struct_state)
    value = endpoint(raw_state, struct_state, goal_count)
    value["raw_state_bytes"] = raw_ref["bytes"]
    value["struct_state_bytes"] = struct_ref["bytes"]
    return value


def compact_lenient(root: Path, frame: str, raw: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"executable": raw.get("executable") is True,
                           "pre_text_sha256": text_sha256(normalize_text(raw.get("preText"))),
                           "pre_struct_sha256": text_sha256(str(raw.get("preStruct") or ""))}
    if out["executable"]:
        gc = int(raw["goalCount"])
        out["goal_count"] = gc
        out["endpoint"] = compact_endpoint(root, frame, str(raw["afterText"]),
                                           str(raw["afterStruct"]), gc)
    else:
        error = str(raw.get("error") or "")
        out["failure_category"] = "parse" if error.startswith("parse:") else "tactic_failure"
        out["diagnostic"] = store_text(root, "diagnostic", error)
    return out


def compact_inspected(root: Path, frame: str, raw: dict[str, Any]) -> dict[str, Any]:
    keys = ("runMode", "envMode", "parseOk", "threw", "goalCount", "errorMessages",
            "warningMessages", "proofHasSorry", "proofHasSyntheticSorry", "selfReference",
            "recursiveSelfUse", "newConstants", "danglingMVars", "proofHasLevelMVars",
            "kernelChecked", "kernelOk")
    out: dict[str, Any] = {key: raw.get(key) for key in keys}
    out["pre_text_sha256"] = text_sha256(normalize_text(raw.get("preText")))
    out["pre_struct_sha256"] = text_sha256(str(raw.get("preStruct") or ""))
    out["messages"] = [
        {"severity": m.get("severity"), "bytes": m.get("bytes"),
         "text": store_text(root, "message", str(m.get("text") or ""))}
        for m in raw.get("messages") or []
    ]
    if raw.get("error") is not None:
        out["error"] = store_text(root, "diagnostic", str(raw["error"]))
    if raw.get("kernelError") is not None:
        out["kernel_error"] = store_text(root, "diagnostic", str(raw["kernelError"]))
    if raw.get("goalCount") is not None and raw.get("afterText") is not None:
        out["endpoint"] = compact_endpoint(root, frame, str(raw["afterText"]),
                                           str(raw.get("afterStruct") or ""), int(raw["goalCount"]))
    return out


def same_outcome(lenient: dict[str, Any], audit: dict[str, Any]) -> bool:
    if lenient["executable"] != (audit.get("threw") is False and audit.get("goalCount") is not None):
        return False
    if not lenient["executable"]:
        return True
    a, b = lenient["endpoint"], audit.get("endpoint") or {}
    return all(a[k] == b.get(k) for k in ("goal_count", "raw_state_sha256", "struct_state_sha256"))


def branch_record(root: Path, frame: str, source: str, tactic: str, lenient_raw: dict[str, Any],
                  audit_raw: dict[str, Any], strict_raw: dict[str, Any],
                  initial: dict[str, Any], position: int | None) -> dict[str, Any]:
    lenient = compact_lenient(root, frame, lenient_raw)
    audit = compact_inspected(root, frame, audit_raw)
    strict = compact_inspected(root, frame, strict_raw)
    ok_strict = strict_success(lenient_raw | {"executable": lenient["executable"]}, strict_raw)
    out = {
        "source": source, "tactic": tactic, "head": tactic_head(tactic),
        "family": tactic_family(tactic), "implementation_group": implementation_group(tactic),
        "candidate_position_frozen": position,
        "lenient": lenient, "audit": audit, "strict": strict,
        "audit_matches_lenient": same_outcome(lenient, audit),
        "strict_success": ok_strict,
        "strict_failure_reason": strict_failure_reason(
            lenient_raw | {"executable": lenient["executable"]}, strict_raw),
        "lenient_changed": {
            kind: lenient["executable"] and lenient["endpoint"][f"key_{kind}"] != initial[f"key_{kind}"]
            for kind in ("raw", "text", "struct")
        },
        "strict_changed": {
            kind: ok_strict and strict["endpoint"][f"key_{kind}"] != initial[f"key_{kind}"]
            for kind in ("raw", "text", "struct")
        },
    }
    return out


def run(args: argparse.Namespace) -> dict[str, Any]:
    inp = read_json(args.input)
    root = Path(inp["artifact_root"]).resolve()
    project = Path(inp["project"]).resolve()
    source = (project / inp["file_path"]).resolve()
    frame = inp["frame"]
    candidates = list(inp["candidates"])
    if not source.is_file() or file_sha256(source) != inp["source_file_sha256"]:
        raise ValueError(f"Exp66 source identity mismatch: {source}")
    lean_file = materialize_lean(Path(args.generated_dir).resolve())
    output = Path(args.output).resolve()
    raw_out = output.with_name(output.name + ".lean-output.json")
    request = {
        "mode": "measure", "source": str(source), "targetPos": int(inp["target_pos"]),
        "targetEndPos": int(inp["target_end_pos"]), "output": str(raw_out),
        "declName": inp["decl_name"], "candidates": candidates,
    }
    process, elapsed = run_lean(project, lean_file, request,
                                output.with_name(output.name + ".request.json"),
                                int(args.timeout), root)
    base: dict[str, Any] = {
        "schema": ROW_SCHEMA, "version": 1, "protocol_version": PROTOCOL_VERSION,
        "worker_version": WORKER_VERSION, "lean_source_sha256": lean_source_sha256(),
        "config_sha256": inp["config_sha256"], "frame": frame,
        "slug": inp["slug"], "commit": inp["commit"], "file_path": inp["file_path"],
        "decl_name": inp["decl_name"], "theorem_id": inp["theorem_id"], "rid": inp["rid"],
        "step": inp["step"], "stratum": inp["stratum"],
        "source_file_sha256": inp["source_file_sha256"],
        "target_pos": inp["target_pos"], "target_end_pos": inp["target_end_pos"],
        "authored_tactic": inp["authored_tactic"],
        "candidate_order": candidates, "candidate_order_sha256": json_sha256(candidates),
        "process": process, "elapsed_seconds_descriptive": elapsed,
    }
    if process.get("returncode") != 0 or not raw_out.is_file():
        base.update({"worker_ok": False, "strict_evaluable": False,
                     "error_type": "lean_process_failure", "branches": []})
        atomic_json_dump(seal(base), output)
        return base
    raw = read_json(raw_out)
    raw_out.unlink(missing_ok=True)
    if raw.get("targetFound") is not True:
        base.update({"target_found": False, "worker_ok": False, "strict_evaluable": False,
                     "error_type": "target_not_found", "branches": []})
        atomic_json_dump(seal(base), output)
        return base
    pre_gc = int(raw.get("preGoalCount") or 0)
    before_text = str(raw.get("beforeText") or "")
    initial = compact_endpoint(root, frame, before_text, str(raw.get("beforeStruct") or ""), pre_gc)
    original = compact_endpoint(root, frame, str(raw.get("originalAfterText") or ""),
                                str(raw.get("originalAfterStruct") or ""),
                                int(raw.get("originalGoalCount") or 0))
    authored = branch_record(root, frame, "authored", inp["authored_tactic"], raw["authored"],
                             raw["auditAuthored"], raw["strictAuthored"], initial, None)
    lenient_raw = list(raw.get("candidates") or [])
    audit_raw = list(raw.get("auditCandidates") or [])
    strict_raw = list(raw.get("strictCandidates") or [])
    complete = (len(lenient_raw) == len(audit_raw) == len(strict_raw) == len(candidates)
                and [x.get("tactic") for x in lenient_raw] == candidates
                and [x.get("tactic") for x in strict_raw] == candidates)
    branches = [branch_record(root, frame, "candidate", tactic, a, b, c, initial, index)
                for index, (tactic, a, b, c) in enumerate(zip(candidates, lenient_raw, audit_raw, strict_raw))]
    pre_text = text_sha256(normalize_text(before_text))
    pre_struct = text_sha256(str(raw.get("beforeStruct") or ""))
    everyone = [authored, *branches]
    same_pre = all(b["lenient"]["pre_text_sha256"] == pre_text
                   and b["lenient"]["pre_struct_sha256"] == pre_struct for b in everyone)
    strict_same_pre = all(b["strict"]["pre_text_sha256"] == pre_text
                          and b["strict"]["pre_struct_sha256"] == pre_struct for b in everyone)
    a_len = authored["lenient"]
    authored_ok = bool(a_len["executable"]
                       and a_len["endpoint"]["key_text"] == original["key_text"]
                       and a_len["endpoint"]["key_struct"] == original["key_struct"])
    a_str = authored["strict"]
    strict_authored_ok = bool(authored["strict_success"]
                              and a_str["endpoint"]["key_text"] == original["key_text"]
                              and a_str["endpoint"]["key_struct"] == original["key_struct"])
    root_ok = normalize_text(before_text) == normalize_text(inp["enumerated_root_state"])
    worker_ok = bool(pre_gc == 1 and root_ok and authored_ok and complete and same_pre)
    base.update({
        "target_found": True, "pre_goal_count": pre_gc,
        "enumerated_state_match": root_ok,
        "position": raw.get("position"), "parent_decl": raw.get("parentDecl"),
        "command_index": raw.get("commandIndex"), "max_heartbeats": raw.get("maxHeartbeats"),
        "env_before_available": raw.get("envBeforeAvailable"),
        "env_before_missing": raw.get("envBeforeMissing"),
        "decl_in_env_before": raw.get("declInEnvBefore"),
        "decl_in_command_env": raw.get("declInCommandEnv"),
        "initial_endpoint": initial, "original_authored_endpoint": original,
        "authored": authored, "branches": branches,
        "complete_candidate_order": complete,
        "same_pre_state_all_branches": same_pre,
        "strict_same_pre_state_all_branches": strict_same_pre,
        "authored_replay_ok": authored_ok, "strict_authored_replay_ok": strict_authored_ok,
        "audit_matches_lenient_all": all(b["audit_matches_lenient"] for b in everyone),
        "worker_ok": worker_ok,
        "strict_evaluable": bool(worker_ok and strict_authored_ok and strict_same_pre),
    })
    atomic_json_dump(seal(base), output)
    return base


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--generated-dir", required=True)
    parser.add_argument("--timeout", type=int, default=1800)
    return parser.parse_args()


if __name__ == "__main__":
    row = run(parse_args())
    print(json.dumps({"worker_ok": row.get("worker_ok"), "strict_evaluable": row.get("strict_evaluable"),
                      "decl_name": row.get("decl_name")}, ensure_ascii=False))
