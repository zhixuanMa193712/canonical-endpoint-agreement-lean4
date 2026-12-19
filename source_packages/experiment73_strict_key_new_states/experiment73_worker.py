"""Execute one Exp73 job at one root in one fresh Lean process and write one sealed row.

This is the worker of Exp69 (fix1) with the keys of Exp73. A job lists branches and, for each,
the continuations to execute from the state it reaches (none for a qualification, a measurement
or a replay). The Lean program writes one line after the root and after every branch, so a
process that times out still leaves the branches it finished. The row keeps, for every step,
the strict outcome and the keys of the state it reached (the corrected textual key, the textual
key of Exp69, the structural key, the strict key and the named key). The printed states go to
the content store; the structural and named records are stored for branches and roots.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import time
from pathlib import Path
from typing import Any

from experiment73_protocol import (
    LEAN_FILE_NAME, LEAN_WORKER_SHA256, PACKAGE_ROOT, PROTOCOL_VERSION, ROW_SCHEMA, V2_PREFIX_SHA256, VERSION,
    WORKER_VERSION,
    atomic_json_dump, endpoint_keys, file_sha256, json_sha256, read_json, seal, step_ok, store_text,
    v2_prefix_sha256,
)

LEAN_SOURCE = PACKAGE_ROOT / LEAN_FILE_NAME
STEP_FLAGS = ("parseOk", "threw", "goalCount", "errorMessages", "warningMessages", "proofHasSorry",
              "selfReference", "recursiveSelfUse", "kernelChecked", "kernelOk")


def materialize_lean(generated: Path) -> Path:
    if v2_prefix_sha256(LEAN_SOURCE) != V2_PREFIX_SHA256:
        raise ValueError("the Lean worker no longer starts with the Exp65 measurement program, version 2")
    if file_sha256(LEAN_SOURCE) != LEAN_WORKER_SHA256:
        raise ValueError("the Lean worker is not the Exp69 continuation worker, version 2")
    generated.mkdir(parents=True, exist_ok=True)
    target = generated / LEAN_FILE_NAME
    expected = file_sha256(LEAN_SOURCE)
    if target.exists():
        if file_sha256(target) != expected:
            raise ValueError(f"generated Lean worker differs from the package copy: {target}")
    else:
        tmp = target.with_name(target.name + f".{os.getpid()}.tmp")
        tmp.write_bytes(LEAN_SOURCE.read_bytes())
        tmp.replace(target)
    return target


def run_lean(project: Path, lean_file: Path, request_path: Path, timeout: int, root: Path) -> dict[str, Any]:
    cmd = ["lake", "env", "lean", "--run", str(lean_file), str(request_path)]
    process = subprocess.Popen(cmd, cwd=project, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               start_new_session=True)
    timed_out = False
    try:
        out, err = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        out, err = "", ""
        for sig, wait in ((signal.SIGTERM, 30), (signal.SIGKILL, None)):
            try:
                os.killpg(process.pid, sig)
            except ProcessLookupError:
                pass
            try:
                out, err = process.communicate(timeout=wait)
                break
            except subprocess.TimeoutExpired:
                continue
    return {"returncode": None if timed_out else process.returncode, "timeout": timed_out,
            "stdout": store_text(root, "process_stdout", (out or "")[-(1 << 20):]),
            "stderr": store_text(root, "process_stderr", (err or "")[-(1 << 20):]),
            "stderr_tail": (err or "")[-4000:]}


def read_lines(path: Path) -> list[dict[str, Any]]:
    """Complete JSON lines; a line cut off by a kill is ignored."""
    if not path.is_file():
        return []
    out = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            break
    return out


def compact_step(root: Path, step: dict[str, Any], full: bool) -> dict[str, Any]:
    out: dict[str, Any] = {"tactic": step.get("tactic"), "ok": step_ok(step)}
    out.update({k: step.get(k) for k in STEP_FLAGS})
    if step.get("error") is not None:
        out["error"] = store_text(root, "diagnostic", str(step["error"]))
        out["error_class"] = "parse" if str(step["error"]).startswith("parse:") else "tactic"
    if step.get("firstError") is not None:
        out["first_error"] = store_text(root, "message", str(step["firstError"]))
    if step.get("kernelError") is not None:
        out["kernel_error"] = store_text(root, "diagnostic", str(step["kernelError"]))
    if step.get("goalCount") is not None and step.get("afterText") is not None:
        raw, struct, named = str(step["afterText"]), str(step.get("afterStruct") or ""), str(step.get("afterNamed") or "")
        keys = endpoint_keys(raw, struct, named, int(step["goalCount"]))
        store_text(root, "state_raw", raw)
        if full:
            store_text(root, "state_struct", struct)
            store_text(root, "state_named", named)
        out["endpoint"] = keys
    if step.get("mainGoalNames"):
        out["names"] = list(step["mainGoalNames"])
    return out


def compact_root(root: Path, line: dict[str, Any]) -> dict[str, Any]:
    out = {k: line.get(k) for k in ("targetFound", "position", "envMode", "maxHeartbeats", "preGoalCount")}
    if line.get("beforeText") is not None:
        out["initial"] = endpoint_keys(str(line["beforeText"]), str(line.get("beforeStruct") or ""),
                                       str(line.get("beforeNamed") or ""), int(line.get("preGoalCount") or 0))
        store_text(root, "state_raw", str(line["beforeText"]))
        store_text(root, "state_struct", str(line.get("beforeStruct") or ""))
        store_text(root, "state_named", str(line.get("beforeNamed") or ""))
        out["original"] = endpoint_keys(str(line.get("originalAfterText") or ""),
                                        str(line.get("originalAfterStruct") or ""), None,
                                        int(line.get("originalGoalCount") or 0))
        store_text(root, "state_raw", str(line.get("originalAfterText") or ""))
        store_text(root, "state_struct", str(line.get("originalAfterStruct") or ""))
    if line.get("authored") is not None:
        out["authored"] = compact_step(root, line["authored"], False)
    return out


def run(args: argparse.Namespace) -> dict[str, Any]:
    inp = read_json(args.input)
    root = Path(inp["artifact_root"]).resolve()
    r = inp["root"]
    project = Path(r["project"]).resolve()
    source = (project / r["file_path"]).resolve()
    output = Path(args.output).resolve()
    base: dict[str, Any] = {
        "schema": ROW_SCHEMA, "version": VERSION, "protocol_version": PROTOCOL_VERSION,
        "worker_version": WORKER_VERSION, "lean_source_sha256": file_sha256(LEAN_SOURCE),
        "job_id": inp["job_id"], "stage": inp["stage"], "kind": inp["kind"], "order": inp.get("order", "forward"),
        "config_sha256": inp["config_sha256"], "root_id": r["root_id"], "slug": r["slug"],
        "file_path": r["file_path"], "decl_name": r["decl_name"], "source_file_sha256": r["source_file_sha256"],
        "requested": [{"member_id": b["member_id"], "tactic": b["tactic"], "continuations": len(b["continuations"]),
                       "continuations_sha256": json_sha256(b["continuations"])} for b in inp["branches"]],
    }
    if not source.is_file() or file_sha256(source) != r["source_file_sha256"]:
        base.update({"worker_ok": False, "error_type": "source_identity_mismatch", "complete": False, "branches": []})
        atomic_json_dump(seal(base), output)
        return base
    lean_file = materialize_lean(root / "generated")
    lines_path = output.with_name(output.name + ".lines.jsonl")
    request_path = output.with_name(output.name + ".request.json")
    request = {"mode": "continue", "source": str(source), "targetPos": int(r["target_pos"]),
               "targetEndPos": int(r["target_end_pos"]), "output": str(lines_path), "declName": r["decl_name"],
               "branches": [{"tactic": b["tactic"], "continuations": b["continuations"]} for b in inp["branches"]]}
    request_path.parent.mkdir(parents=True, exist_ok=True)
    request_path.write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
    started = time.monotonic()
    process = run_lean(project, lean_file, request_path, int(args.timeout), root)
    elapsed = time.monotonic() - started
    lines = read_lines(lines_path)
    full = inp["kind"] != "continue"
    root_line = next((x for x in lines if x.get("kind") == "root"), None)
    branch_lines = [x for x in lines if x.get("kind") == "branch"]
    ended = any(x.get("kind") == "end" for x in lines)
    branches = []
    for x in branch_lines:
        index = int(x["index"])
        req = inp["branches"][index]
        if x["branch"].get("tactic") != req["tactic"]:
            raise ValueError(f"Exp73 branch order changed in {inp['job_id']}")
        steps = [compact_step(root, s, full) for s in x.get("continuations") or []]
        if x.get("continued") and [s["tactic"] for s in steps] != req["continuations"]:
            raise ValueError(f"Exp73 continuation order changed in {inp['job_id']}")
        branches.append({"index": index, "member_id": req["member_id"], "branch": compact_step(root, x["branch"], True),
                         "continued": bool(x.get("continued")), "continuations": steps})
    complete = bool(ended and root_line is not None and len(branches) == len(inp["branches"]))
    base.update({
        "process": process, "elapsed_seconds_descriptive": elapsed, "lines": len(lines),
        "root": compact_root(root, root_line) if root_line else None,
        "branches": branches, "complete": complete,
        "worker_ok": bool(root_line and root_line.get("targetFound") is True and process["returncode"] == 0 and complete),
        "error_type": None if complete else ("timeout" if process["timeout"] else
                                            "lean_process_failure" if process["returncode"] != 0 else "incomplete"),
    })
    atomic_json_dump(seal(base), output)
    lines_path.unlink(missing_ok=True)
    return base


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--timeout", type=int, required=True)
    return parser.parse_args()


if __name__ == "__main__":
    row = run(parse_args())
    print(json.dumps({"job_id": row["job_id"], "complete": row.get("complete"), "worker_ok": row.get("worker_ok")}))
