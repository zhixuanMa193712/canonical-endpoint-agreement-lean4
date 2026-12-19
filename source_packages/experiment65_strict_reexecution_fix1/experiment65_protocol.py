"""Protocol primitives for Experiment 65, strict re-execution of the 608 roots.

Exp65 re-executes the 96 roots of the case series and the 512 roots of the
strict frame with the archived 23-program panel. Every branch is executed three
times in one fresh Lean process per root:

* ``lenient``: the Exp51 execution path, copied verbatim, which reproduces the
  archived endpoints;
* ``lenient_audit``: the same options again, with the message log and the proof
  term recorded, so the archived successes can be decomposed;
* ``strict``: error recovery off, elaboration errors not turned into ``sorry``,
  the environment taken from before the declaration's command, messages and
  proof term recorded, and closing proofs re-checked by the kernel.

This module holds the constants, the canonicalizers, and the frozen strict
success rule. It imports nothing from earlier experiments.

Correction fix1. The first execution (root ``artifacts/v65/strict_reexecution``)
used version 1 of the measurement program, whose kernel check rejected valid
closing proofs. That root is kept unchanged. This package executes the same
frame with version 2 under ``artifacts/v65/strict_reexecution_fix1``; see FIX.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import uuid
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

PACKAGE_ROOT = Path(__file__).resolve().parent
MZX_ROOT = Path(os.environ.get("MZX_ROOT", PACKAGE_ROOT.parent)).resolve()
ARTIFACT_ROOT = Path(os.environ.get(
    "EXP65_ROOT", MZX_ROOT / "artifacts/v65/strict_reexecution_fix1")).resolve()
CHECKOUT_ROOT = Path(os.environ.get(
    "EXP65_CHECKOUT_ROOT", MZX_ROOT / "external_repos/experiment65_strict")).resolve()

VERSION = 1
PROTOCOL_VERSION = "experiment65-strict-reexecution-v1"
ROW_SCHEMA = "experiment65-root-row-v1"
WORKER_VERSION = "experiment65-strict-worker-v2"
LEAN_FILE_NAME = "Experiment65StrictWorker.lean"
TARGET_TOOLCHAIN = "leanprover/lean4:v4.27.0"

# Correction fix1: what changed against the frozen and executed first root, which is kept.
FIX = {
    "suffix": "fix1",
    "predecessor_root": "artifacts/v65/strict_reexecution",
    "predecessor_protocol_sha256": "e0996d705515728ddd58d300f8c40861d1219bdf285f1e7198ee14b94076537a",
    "predecessor_worker_sha256": "1cc8753ce189149f22f4acfe1d491809020c9cbf481197f199b0af581173d80b",
    "worker_sha256": "0412ad1a87c8cf5a3ef5fd7936e866fab3a82b089e1ecdb7b0baf65592e67c76",
    "defect": ("the kernel check of measurement program version 1 rejected valid closing proofs: local "
               "contexts whose declarations still mention assigned metavariables (a let, a have with a "
               "stated type), universe metavariables of the local context or the goal (an auto-bound "
               "implicit in a theorem header), and goals that are data (a Decidable instance)"),
    "change": ("version 2 instantiates the assigned metavariables, turns the universe metavariables of the "
               "declaration type into universe parameters as the elaborator does, and checks a data goal "
               "as an opaque definition; expression metavariables and universe metavariables that occur "
               "only in the proof are still rejected; nothing else in the program changed"),
    "unchanged": ["frame", "panels", "strict success rule", "analysis plan", "seeds", "resources"],
}
PREDECESSOR_ROOT = Path(os.environ.get(
    "EXP65_PREDECESSOR_ROOT", MZX_ROOT / FIX["predecessor_root"])).resolve()
# Directories copied byte for byte from the predecessor root into the fix1 root.
COPIED_FROM_PREDECESSOR = ("frame", "environment")

# Archived inputs. The archives are read-only; only these exact files are accepted.
SOURCE_ARCHIVES = {
    "exp64": {
        "name": "experiment64_strict_v427_external_replication_results.zip",
        "sha256": "2aaebc31501b5946a6dcfb7a279d2dda0cdd4cf20160f7e49ec63674e5411130",
        "prefix": "artifacts/v64/strict_v427_external_replication/",
    },
    "exp50": {
        "name": "experiment50_independent_reexecution_fix1_results.zip",
        "sha256": "111e3e2e9b0686dc18240120ee065953a3d28cf09f3dd39ac3515c5542a8f78f",
        "prefix": "artifacts/",
    },
}
# The Exp51 live worker whose Lean source the lenient path copies.
EXP51_LIVE_WORKER_SHA256 = "c472171177c29f48d9b633887656287a7f75fc54e8707bafb8205a925eb9e0b0"

FRAMES = ("case_series", "strict_frame")
EXPECTED_ROOTS = {"case_series": 96, "strict_frame": 512}
EXPECTED_REPOSITORIES = {"case_series": 4, "strict_frame": 32}
CANDIDATES_PER_ROOT = 23

DEFAULT_JOBS = 12
DEFAULT_LEAN_TIMEOUT = 1800
DEFAULT_BUILD_TIMEOUT = 14400
BOOTSTRAP_SEED = 650065
BOOTSTRAP_REPLICATES = 10_000

# ---------------------------------------------------------------------------
# Canonicalizers

GENERATED_ID_RE = re.compile(r"(?:(?:\?m\.|_uniq\.|_let_match\.|_match\.)\d+|✝\d*)")
WS_RE = re.compile(r"[ \t]+")
# The Exp51 lineage (Exp51, Exp53, Exp64) stored its textual records with
# over-escaped patterns. They are reproduced here only to compare with the
# archived text records; no Exp65 result uses them.
LEGACY_EXP51_GENERATED_ID_RE = re.compile(
    r"(?:(?:\\?m\\.|_uniq\\.|_let_match\\.|_match\\.)\\d+|✝\\d*)")
LEGACY_EXP51_WS_RE = re.compile(r"[ \\t]+")


def normalize_text(value: Any) -> str:
    """kappa_text as defined in the manuscript (the Exp49 implementation)."""
    s = str(value or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    s = GENERATED_ID_RE.sub("<GEN>", s)
    return "\n".join(WS_RE.sub(" ", line.strip()) for line in s.splitlines() if line.strip())


def normalize_text_exp51_legacy(value: Any) -> str:
    """The textual record actually stored by the Exp51 lineage."""
    s = str(value or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    s = LEGACY_EXP51_GENERATED_ID_RE.sub("<GEN>", s)
    return "\n".join(
        LEGACY_EXP51_WS_RE.sub(" ", line.strip()) for line in s.splitlines() if line.strip())


def archived_text_normalizer(frame: str):
    return normalize_text if frame == "case_series" else normalize_text_exp51_legacy


def tactic_head(tactic: str) -> str:
    s = tactic.strip()
    if not s:
        return "<empty>"
    return re.split(r"[\s\[({|;]+", s, maxsplit=1)[0] or "<empty>"


# Declared genealogy (Section 2 of the manuscript); the deduplicated view drops
# direct suggestions and keeps the first program of each group.
GENEALOGY_GROUP = {
    "simp": "simp", "simpa": "simp", "simp_all": "simp",
    "aesop": "aesop", "aesop?": "aesop", "ring": "ring", "ring_nf": "ring",
}
DIRECT_SUGGESTIONS = {"aesop?", "exact?"}
# Implementation grouping, defined post hoc in the manuscript and prespecified here.
IMPLEMENTATION_GROUP = {
    "simp": "simplifier", "simpa": "simplifier", "simp_all": "simplifier",
    "norm_num": "simplifier", "aesop": "simplifier", "aesop?": "simplifier",
    "ring": "ring", "ring_nf": "ring", "exact?": "search", "solve_by_elim": "search",
    "decide": "decide", "native_decide": "decide",
}
FAMILY_BY_HEAD = {
    "rfl": "reflexive_closure", "assumption": "context_closure",
    "trivial": "context_closure", "contradiction": "context_closure",
    "solve_by_elim": "context_closure", "apply_assumption": "context_closure",
    "simp": "simplification", "simpa": "simplification", "simp_all": "simplification",
    "aesop": "automation", "aesop?": "automation", "norm_num": "arithmetic_normalization",
    "omega": "arithmetic_decision", "linarith": "linear_arithmetic",
    "nlinarith": "nonlinear_arithmetic", "ring": "ring_normalization",
    "ring_nf": "ring_normalization", "positivity": "positivity", "decide": "decision",
    "native_decide": "decision", "constructor": "structural", "left": "structural",
    "right": "structural", "ext": "extensionality", "fun_prop": "function_property",
    "exact?": "suggestion", "intro": "binder", "intros": "binder",
}


def implementation_group(tactic: str) -> str:
    return IMPLEMENTATION_GROUP.get(tactic, tactic)


def tactic_family(tactic: str) -> str:
    head = tactic_head(tactic)
    return FAMILY_BY_HEAD.get(head, f"other:{head}")


def deduplicated_panel(order: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for tactic in order:
        if tactic in DIRECT_SUGGESTIONS:
            continue
        group = GENEALOGY_GROUP.get(tactic, tactic)
        if group in seen:
            continue
        seen.add(group)
        out.append(tactic)
    return out


# ---------------------------------------------------------------------------
# Frozen strict success rule

STRICT_RULE = {
    "name": "exp65-strict-success-v1",
    "text": (
        "A branch succeeds strictly if and only if it succeeds under the archived "
        "(lenient) rule, the strict execution returns without an exception, the strict "
        "message log has no error-severity message, the strict proof term contains no "
        "sorryAx, refers neither to the declaration's constant nor to its recursive "
        "placeholder, and, when no goal remains, the closed proof passes the kernel check."
    ),
    "root_rule": (
        "A root is strictly evaluable if it is evaluable under the lenient rule and the "
        "authored step succeeds strictly and reaches the original endpoint under the "
        "textual and the structural representation."
    ),
}


def strict_success(lenient: Mapping[str, Any], strict: Mapping[str, Any]) -> bool:
    if lenient.get("executable") is not True:
        return False
    if strict.get("threw") is not False or strict.get("goalCount") is None:
        return False
    if int(strict.get("errorMessages") or 0) != 0:
        return False
    if strict.get("proofHasSorry") is not False:
        return False
    if strict.get("selfReference") is not False or strict.get("recursiveSelfUse") is not False:
        return False
    if int(strict["goalCount"]) == 0 and strict.get("kernelOk") is not True:
        return False
    return True


def strict_failure_reason(lenient: Mapping[str, Any], strict: Mapping[str, Any]) -> str | None:
    """First reason in a fixed order; None when the branch succeeds strictly."""
    if lenient.get("executable") is not True:
        return "lenient_failure"
    if strict.get("parseOk") is False:
        return "strict_parse"
    if strict.get("threw") is not False or strict.get("goalCount") is None:
        return "strict_exception"
    if int(strict.get("errorMessages") or 0) != 0:
        return "error_message"
    if strict.get("proofHasSorry") is not False:
        return "sorry"
    if strict.get("selfReference") is not False:
        return "self_reference"
    if strict.get("recursiveSelfUse") is not False:
        return "recursive_self_use"
    if int(strict["goalCount"]) == 0 and strict.get("kernelOk") is not True:
        return "kernel"
    return None


# ---------------------------------------------------------------------------
# Hashing and files


def file_sha256(path: str | Path, chunk_size: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(chunk_size), b""):
            digest.update(block)
    return digest.hexdigest()


def text_sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def json_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def json_sha256(value: Any) -> str:
    return hashlib.sha256(json_bytes(value)).hexdigest()


def seal(value: dict[str, Any]) -> dict[str, Any]:
    value["record_sha256"] = json_sha256({k: v for k, v in value.items() if k != "record_sha256"})
    return value


def assert_sealed(value: Mapping[str, Any], label: str) -> None:
    expected = json_sha256({k: v for k, v in value.items() if k != "record_sha256"})
    if value.get("record_sha256") != expected:
        raise ValueError(f"{label} record hash changed")


def read_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines()
            if line.strip()]


def atomic_write_text(path: str | Path, text: str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, raw = tempfile.mkstemp(prefix=target.name + ".", dir=str(target.parent))
    tmp = Path(raw)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, target)
    finally:
        if tmp.exists():
            tmp.unlink()


def atomic_json_dump(value: Any, path: str | Path) -> None:
    atomic_write_text(path, json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def atomic_jsonl_dump(rows: Iterable[Mapping[str, Any]], path: str | Path) -> None:
    atomic_write_text(path, "".join(
        json.dumps(dict(row), ensure_ascii=False, sort_keys=True) + "\n" for row in rows))


def exclusive_create_json(path: str | Path, value: Mapping[str, Any]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(target), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(dict(value), handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())


def store_text(root: str | Path, category: str, value: str) -> dict[str, Any]:
    sha = text_sha256(value)
    path = Path(root) / "content_store" / category / sha[:2] / f"{sha}.txt"
    if path.exists():
        if path.read_text(encoding="utf-8") != value:
            raise ValueError(f"content-address collision: {path}")
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + f".{os.getpid()}.{uuid.uuid4().hex}.tmp")
        tmp.write_text(value, encoding="utf-8")
        os.replace(tmp, path)
    return {"sha256": sha, "bytes": len(value.encode("utf-8"))}


def load_text(root: str | Path, category: str, sha: str) -> str:
    return (Path(root) / "content_store" / category / sha[:2] / f"{sha}.txt").read_text(
        encoding="utf-8")


def safe_slug(slug: str) -> str:
    value = slug.replace("/", "__")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+__[A-Za-z0-9_.-]+", value):
        raise ValueError(f"unsafe GitHub slug: {slug}")
    return value


def ensure_scoped_path(path: Path, root: Path) -> Path:
    resolved_root = root.resolve()
    resolved = path.resolve(strict=False)
    if resolved == resolved_root or not resolved.is_relative_to(resolved_root):
        raise ValueError(f"path escaped scoped root: {resolved}")
    return resolved


def endpoint(raw_state: str, struct_state: str, goal_count: int) -> dict[str, Any]:
    """State hashes for the three representations of one endpoint.

    Keys compare the state content and the goal count only, so they do not
    depend on the schema labels that earlier runners wrote into their records.
    """
    text_state = normalize_text(raw_state)
    return {
        "goal_count": goal_count,
        "terminal": goal_count == 0,
        "raw_state_sha256": text_sha256(raw_state),
        "text_state_sha256": text_sha256(text_state),
        "struct_state_sha256": text_sha256(struct_state),
        "key_raw": json_sha256(["raw", text_sha256(raw_state), goal_count]),
        "key_text": json_sha256(["text", text_sha256(text_state), goal_count]),
        "key_struct": json_sha256(["struct", text_sha256(struct_state), goal_count]),
    }


def quantile(values: Sequence[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(float(v) for v in values)
    return ordered[min(len(ordered) - 1, max(0, int(p * len(ordered))))]


PACKAGE_FILES = (
    "experiment65_protocol.py",
    "Experiment65StrictWorker.lean",
    "experiment65_worker.py",
    "build_exp65_frame.py",
    "prepare_exp65_checkouts.py",
    "preflight_exp65.py",
    "freeze_exp65.py",
    "run_exp65.py",
    "run_exp65_server_safe.sh",
    "compare_exp65_reference.py",
    "analyze_exp65.py",
    "audit_exp65.py",
    "export_exp65.py",
    "make_fix1_root.py",
    "compare_fix1.py",
    "tests/StrictCases.lean",
    "tests/KernelCases.lean",
    "tests/kernel_cases_expected.json",
    "tests/lean-toolchain",
    "tests/strict_cases_expected.json",
    "tests/test_exp65_static.py",
    "README_SERVER.md",
)


def implementation_locks() -> list[dict[str, Any]]:
    rows = []
    for name in PACKAGE_FILES:
        path = PACKAGE_ROOT / name
        if not path.is_file():
            raise FileNotFoundError(path)
        rows.append({"path": name, "bytes": path.stat().st_size, "sha256": file_sha256(path)})
    return rows


def validate_locks(protocol: Mapping[str, Any]) -> None:
    if list(protocol.get("implementation_locks", [])) != implementation_locks():
        raise ValueError("Exp65 implementation changed after freeze")
