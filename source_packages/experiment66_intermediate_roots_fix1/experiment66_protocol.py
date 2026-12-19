"""Protocol primitives for Experiment 66, roots in the middle of proofs.

Exp66 samples tactic steps from the middle of proofs in the 36 repositories of
Exp65 and executes the 23-program panel at them with the Exp65 measurement
worker, unchanged. Only the position of the root differs from Exp65, so the
comparison with the Exp65 roots at theorem starts isolates that one factor.

The pipeline is

1. verify the Exp65 checkouts (no rebuild);
2. enumerate every tactic step of every built source file (no tactic runs);
3. build the sampling pool and freeze it;
4. qualify pool steps in key order by replaying only the authored step, and
   freeze the selected roots;
5. preflight, freeze the protocol, run, analyse, audit, export.

This module holds the constants, the canonicalizers, the frozen strict
success rule (identical to Exp65), and the sampling rule.

Correction fix1. The first execution (root ``artifacts/v66/intermediate_roots``)
used version 1 of the measurement program, whose kernel check rejected valid
closing proofs. That root is kept unchanged. This package executes the same
roots with version 2 under ``artifacts/v66/intermediate_roots_fix1``; see FIX.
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
    "EXP66_ROOT", MZX_ROOT / "artifacts/v66/intermediate_roots_fix1")).resolve()
EXP65_ROOT = Path(os.environ.get(
    "EXP65_ROOT", MZX_ROOT / "artifacts/v65/strict_reexecution")).resolve()

VERSION = 1
PROTOCOL_VERSION = "experiment66-intermediate-roots-v1"
ROW_SCHEMA = "experiment66-root-row-v1"
WORKER_VERSION = "experiment65-strict-worker-v2"
LEAN_FILE_NAME = "Experiment65StrictWorker.lean"
ENUMERATE_FILE_NAME = "Experiment66EnumerateWorker.lean"
TARGET_TOOLCHAIN = "leanprover/lean4:v4.27.0"

# The measurement program is the Exp65 Lean worker, byte for byte: version 2, the one of the
# Exp65 fix1 root (correction fix1, see FIX).
EXP65_LEAN_WORKER_SHA256 = "0412ad1a87c8cf5a3ef5fd7936e866fab3a82b089e1ecdb7b0baf65592e67c76"
# The exported Exp65 results; the comparison arm is read from this archive only.
EXP65_RESULTS = {
    "name": "experiment65_strict_reexecution_results.zip",
    "sha256": "f6dd091aa76f7119dea34153fe170754eac1c6bd97c7443bdccea9a4297d1d7f",
    "prefix": "artifacts/v65/strict_reexecution/",
}

# The comparison arm of the fix1 root: the Exp65 fix1 export, produced with the same program.
# Its archive hash is recorded when the fix1 protocol is frozen.
START_ARM_RESULTS = {
    "name": "experiment65_strict_reexecution_fix1_results.zip",
    "prefix": "artifacts/v65/strict_reexecution_fix1/",
    "frame_roots_sha256": "96a752142a97c7c59d2d8fbf9243457677dba3ef15ed7bda492ad1775a47dafe",
    "predecessor_protocol_sha256": "e0996d705515728ddd58d300f8c40861d1219bdf285f1e7198ee14b94076537a",
    "worker_sha256": EXP65_LEAN_WORKER_SHA256,
}

# Correction fix1: what changed against the frozen and executed first root, which is kept.
FIX = {
    "suffix": "fix1",
    "predecessor_root": "artifacts/v66/intermediate_roots",
    "predecessor_protocol_sha256": "7f9068d137465f7143611db8de23373995441c2086a9d14b87d710affae820f2",
    "predecessor_worker_sha256": "1cc8753ce189149f22f4acfe1d491809020c9cbf481197f199b0af581173d80b",
    "worker_sha256": EXP65_LEAN_WORKER_SHA256,
    "defect": ("the kernel check of measurement program version 1 rejected valid closing proofs: local "
               "contexts whose declarations still mention assigned metavariables (a let, a have with a "
               "stated type), universe metavariables of the local context or the goal (an auto-bound "
               "implicit in a theorem header), and goals that are data (a Decidable instance)"),
    "change": ("version 2 instantiates the assigned metavariables, turns the universe metavariables of the "
               "declaration type into universe parameters as the elaborator does, and checks a data goal "
               "as an opaque definition; expression metavariables and universe metavariables that occur "
               "only in the proof are still rejected; nothing else in the program changed; the start arm "
               "is read from the Exp65 fix1 export, which used the same program"),
    "unchanged": ["enumeration", "pool", "qualification", "frame", "panels", "strict success rule",
                  "analysis plan", "seeds", "resources"],
}
PREDECESSOR_ROOT = Path(os.environ.get(
    "EXP66_PREDECESSOR_ROOT", MZX_ROOT / FIX["predecessor_root"])).resolve()
# Directories copied byte for byte from the predecessor root into the fix1 root. The selection
# (qualification) used only lenient fields of the program, which version 2 leaves unchanged.
COPIED_FROM_PREDECESSOR = ("environment", "enumeration", "pool", "qualification", "frame")

FRAMES = ("case_series", "strict_frame")
EXPECTED_REPOSITORIES = {"case_series": 4, "strict_frame": 32}
CANDIDATES_PER_ROOT = 23

# Sampling rule (frozen with the pool).
SAMPLE_SEED = 660066
STRATA = ("step_2", "steps_3_5", "steps_6_plus")
QUOTAS = {
    "case_series": {"step_2": 8, "steps_3_5": 8, "steps_6_plus": 8},
    "strict_frame": {"step_2": 3, "steps_3_5": 3, "steps_6_plus": 2},
}
# Strata are filled from the rarest to the most common, so that the rule of one
# root per theorem does not use up long proofs in the step-2 stratum first.
STRATUM_FILL_ORDER = ("steps_6_plus", "steps_3_5", "step_2")
SPARES_PER_REPOSITORY = 1
PILOT_REPOSITORIES = {"case_series": 4, "strict_frame": 12}

DEFAULT_JOBS = 12
DEFAULT_LEAN_TIMEOUT = 1800
DEFAULT_ENUMERATION_TIMEOUT = 3600
BOOTSTRAP_SEED = 660166
BOOTSTRAP_REPLICATES = 10_000

# The candidate library of the Exp51 lineage. The panel at a root is the first
# 23 entries that differ from the authored step, exactly as in Exp51 and Exp64.
ALTERNATIVE_LIBRARY = (
    "rfl", "assumption", "trivial", "contradiction", "simp", "simpa",
    "simp_all", "aesop", "aesop?", "norm_num", "omega", "linarith",
    "nlinarith", "ring", "ring_nf", "positivity", "decide",
    "native_decide", "constructor", "ext", "fun_prop", "solve_by_elim",
    "exact?", "apply_assumption", "tauto", "left", "right", "intro",
    "intros", "all_goals simp", "all_goals aesop",
    "first | rfl | assumption",
)


def expected_alternatives(authored: str) -> list[str]:
    return [x for x in ALTERNATIVE_LIBRARY if x != authored][:CANDIDATES_PER_ROOT]


# Source-file and theorem rules of the Exp51 enumeration, applied unchanged.
EXCLUDED_PARTS = {".git", ".lake", "lake-packages", "build", "vendor", "vendored",
                  "generated", "benchmark", "benchmarks", "deps", "dependencies",
                  "test", "tests"}
GENERATED_MARKERS = ("automatically generated", "generated by", "do not edit")
INCOMPLETE_PROOF_RE = re.compile(r"(^|\W)(sorry|admit)(\W|$)")
SEQUENCE_KINDS = ("Lean.Parser.Tactic.tacticSeq1Indented", "Lean.Parser.Tactic.tacticSeqBracketed")
BULLET_KIND = "Lean.cdot"


def excluded_source(relative: str) -> bool:
    return bool({x.lower() for x in Path(relative).parts} & EXCLUDED_PARTS)


def stratum_of(step: int) -> str | None:
    if step == 2:
        return "step_2"
    if 3 <= step <= 5:
        return "steps_3_5"
    if step >= 6:
        return "steps_6_plus"
    return None


def selection_key(slug: str, file_path: str, decl: str, start: int, stop: int) -> str:
    return json_sha256([SAMPLE_SEED, slug, file_path, decl, start, stop])


# ---------------------------------------------------------------------------
# Canonicalizers

GENERATED_ID_RE = re.compile(r"(?:(?:\?m\.|_uniq\.|_let_match\.|_match\.)\d+|✝\d*)")
WS_RE = re.compile(r"[ \t]+")


def normalize_text(value: Any) -> str:
    """kappa_text as defined in the manuscript (the Exp49 implementation)."""
    s = str(value or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    s = GENERATED_ID_RE.sub("<GEN>", s)
    return "\n".join(WS_RE.sub(" ", line.strip()) for line in s.splitlines() if line.strip())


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
    "experiment66_protocol.py",
    "Experiment65StrictWorker.lean",
    "Experiment66EnumerateWorker.lean",
    "experiment66_worker.py",
    "verify_exp66_checkouts.py",
    "enumerate_exp66.py",
    "build_exp66_pool.py",
    "qualify_exp66.py",
    "preflight_exp66.py",
    "freeze_exp66.py",
    "run_exp66.py",
    "run_exp66_server_safe.sh",
    "analyze_exp66.py",
    "audit_exp66.py",
    "export_exp66.py",
    "make_fix1_root.py",
    "compare_fix1.py",
    "tests/StrictCases.lean",
    "tests/KernelCases.lean",
    "tests/kernel_cases_expected.json",
    "tests/IntermediateCases.lean",
    "tests/lean-toolchain",
    "tests/strict_cases_expected.json",
    "tests/intermediate_cases_expected.json",
    "tests/test_exp66_static.py",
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
        raise ValueError("Exp66 implementation changed after freeze")
