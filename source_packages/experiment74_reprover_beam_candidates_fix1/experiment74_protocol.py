"""Protocol primitives for Experiment 74, the duplicate frequency of ReProver's own beam search.

Exp67 sampled the ReProver tactic generator (leandojo-lean4-tacgen-byt5-small)
at temperature 1.0, but ReProver itself proposes tactics by beam search. Exp74
asks how often beam search proposals reach the same state. At every formal and
pilot root of Exp67 (the Exp65 theorem starts and the Exp66 middle-of-proof
roots, with the states Exp67 showed the models), the generator runs beam
search six times, with 2, 4, 8, 16, 32 and 64 beams, each returning as many
sequences as it has beams. The outputs of the six searches are merged into one
candidate list per root, frozen before Lean sees them, and executed at their
root with the Exp65 measurement worker, version 2, the program Exp67 used. The
measures of Exp67 are then computed for each beam width separately, for the
textual, the structural and the combined (both) representation. The Exp67
rows of the same roots give the comparison with sampling.

This module holds the constants, the canonicalizers, the frozen strict success
rule (identical to Exp65 and Exp67), the generation settings and the candidate
rules. Everything here except generate_exp74.py uses the standard library only.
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
    "EXP74_ROOT", MZX_ROOT / "artifacts/v74/reprover_beam_candidates")).resolve()
# The checkouts of the Exp65 repositories (verified as Exp67 did).
EXP65_ROOT = Path(os.environ.get(
    "EXP65_ROOT", MZX_ROOT / "artifacts/v65/strict_reexecution")).resolve()
MODEL_DIR = Path(os.environ.get("EXP74_MODEL_DIR", MZX_ROOT / "models/reprover_byt5_small")).resolve()

VERSION = 1
PROTOCOL_VERSION = "experiment74-reprover-beam-candidates-v1"
ROW_SCHEMA = "experiment74-chunk-row-v1"
WORKER_VERSION = "experiment65-strict-worker-v2"
LEAN_FILE_NAME = "Experiment65StrictWorker.lean"
TARGET_TOOLCHAIN = "leanprover/lean4:v4.27.0"
# The measurement program, version 2 (correction fix1), the one Exp67 used.
EXP65_LEAN_WORKER_SHA256 = "0412ad1a87c8cf5a3ef5fd7936e866fab3a82b089e1ecdb7b0baf65592e67c76"
EXP65_RESULTS = {
    "name": "experiment65_strict_reexecution_results.zip",
    "sha256": "f6dd091aa76f7119dea34153fe170754eac1c6bd97c7443bdccea9a4297d1d7f",
    "prefix": "artifacts/v65/strict_reexecution/",
}
# The Exp67 results: its inputs (roots and states) and, for the comparison, its ReProver rows.
EXP67_RESULTS = {
    "name": "experiment67_model_candidates_results.zip",
    "sha256": "fc117474145ff99c2a47f5f603a879cc43691c2a55356f3379d4b16ece563550",
    "prefix": "artifacts/v67/model_candidates/",
    "inputs_receipt_record_sha256": "5c12cb87715b183635b8aad9c4b77264de279d6b3e238db9a74e3b30a00fbc18",
    "model": "reprover_byt5_small",
}
FRAMES = ("case_series", "strict_frame")
EXPECTED_REPOSITORIES = {"case_series": 4, "strict_frame": 32}
DEFAULT_JOBS = 12
DEFAULT_LEAN_TIMEOUT = 3600
BOOTSTRAP_SEED = 740167
BOOTSTRAP_REPLICATES = 10_000

# ---------------------------------------------------------------------------
# Generation (frozen before the formal generation)

MODEL = "reprover_byt5_small"
MODEL_SPEC = {
    "repository": "kaiyuy/leandojo-lean4-tacgen-byt5-small", "revision": "67a2c53cc36186fe8539d0a342fc42c50edc68fd",
    "license": "MIT", "architecture": "seq2seq", "dtype": "float32",
    # The generator's own limits, as in Exp67: inputs truncated at 2300 bytes, outputs up to 512 bytes.
    "max_new_tokens": 512, "max_input_tokens": 2300,
    # The model files of Exp67 (files_sha256 of its generation protocol).
    "files_sha256": "b1f743af55edf2655c9d345c413b5efa0d8f86e5d9dbbc0607788d0847d430d2",
}
WIDTHS = (2, 4, 8, 16, 32, 64)
PRIMARY_WIDTH = 64
# Beam search as in ReProver's tactic generator: num_return_sequences = num_beams, no sampling, length penalty 0.
BEAM = {"do_sample": False, "length_penalty": 0.0, "early_stopping": False}


def prompt_for(state: str) -> str:
    return state


# ---------------------------------------------------------------------------
# Candidates (frozen with the generation protocol)

CHUNK_SIZE = 32
# Tactics that would run arbitrary programs are not executed.
BLOCKED_SUBSTRINGS = ("run_tac", "run_cmd", "run_elab", "#eval", "#exit", "IO.Process", "IO.FS", "unsafe")


def candidate_key(text: str) -> str:
    """Outputs whose text agrees after collapsing white space are one candidate."""
    return " ".join(text.split())


def candidate_status(text: str) -> str:
    stripped = text.strip()
    if not stripped:
        return "empty"
    if any(b in stripped for b in BLOCKED_SUBSTRINGS):
        return "blocked"
    return "candidate"


def build_beam_candidates(widths: Mapping[str, Mapping[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """One candidate list for the six searches of a root.

    The widths are read from the widest down, each in beam order; a candidate is
    added the first time its key appears. ``ranks`` gives, for every width whose
    output holds the candidate, the rank of its first occurrence there, so that
    the candidate set of any width can be recovered. Empty and blocked outputs
    are counted per width and dropped.
    """
    groups: dict[str, dict[str, Any]] = {}
    excluded: dict[str, dict[str, int]] = {}
    for width in sorted(WIDTHS, reverse=True):
        out = widths.get(str(width)) or {}
        seen_here: set[str] = set()
        for rank, text in enumerate(out.get("texts") or []):
            status = candidate_status(str(text))
            if status != "candidate":
                excluded.setdefault(str(width), {}).setdefault(status, 0)
                excluded[str(width)][status] += 1
                continue
            key = candidate_key(str(text))
            if key not in groups:
                groups[key] = {"text": str(text).strip(), "key": key, "order": len(groups), "ranks": {}}
            if key not in seen_here:
                seen_here.add(key)
                groups[key]["ranks"][str(width)] = rank
    ordered = sorted(groups.values(), key=lambda g: g["order"])
    return ordered, excluded


def width_candidates(candidates: Sequence[Mapping[str, Any]], width: int) -> list[Mapping[str, Any]]:
    """The candidates of one beam width, in that width's beam order."""
    mine = [c for c in candidates if str(width) in c["ranks"]]
    return sorted(mine, key=lambda c: c["ranks"][str(width)])


def chunks(texts: Sequence[str]) -> list[list[str]]:
    return [list(texts[i:i + CHUNK_SIZE]) for i in range(0, len(texts), CHUNK_SIZE)]


# Implementation groups: those of the manuscript (used in Exp65 and Exp66),
# extended to tactics with arguments. A name not listed is its own group.
IMPLEMENTATION_GROUP_EXTENDED = {
    "simp": "simplifier", "simpa": "simplifier", "simp_all": "simplifier",
    "norm_num": "simplifier", "aesop": "simplifier", "aesop?": "simplifier",
    "ring": "ring", "ring_nf": "ring", "exact?": "search", "solve_by_elim": "search",
    "decide": "decide", "native_decide": "decide",
    # extensions for tactics with arguments
    "simp?": "simplifier", "simpa?": "simplifier", "simp_all?": "simplifier", "dsimp": "simplifier",
    "simp_arith": "simplifier", "simp_rw": "simplifier", "field_simp": "simplifier", "norm_num1": "simplifier",
    "rw": "rewriting", "rwa": "rewriting", "rewrite": "rewriting", "erw": "rewriting",
    "nth_rewrite": "rewriting", "nth_rw": "rewriting",
    "ring1": "ring", "apply?": "search",
}


def group_of(head: str) -> str:
    return IMPLEMENTATION_GROUP_EXTENDED.get(head, head)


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
    "experiment74_protocol.py",
    "Experiment65StrictWorker.lean",
    "experiment74_worker.py",
    "verify_exp74_checkouts.py",
    "build_exp74_inputs.py",
    "generate_exp74.py",
    "build_exp74_candidates.py",
    "preflight_exp74.py",
    "freeze_exp74_generation.py",
    "freeze_exp74.py",
    "run_exp74.py",
    "run_exp74_server_safe.sh",
    "analyze_exp74.py",
    "audit_exp74.py",
    "export_exp74.py",
    "tests/StrictCases.lean",
    "tests/KernelCases.lean",
    "tests/lean-toolchain",
    "tests/strict_cases_expected.json",
    "tests/kernel_cases_expected.json",
    "tests/test_exp74_static.py",
    "README_SERVER.md",
)
# Files frozen before the formal generation (the inputs, the generator and the candidate rules).
GENERATION_FILES = ("experiment74_protocol.py", "build_exp74_inputs.py", "generate_exp74.py",
                    "build_exp74_candidates.py")


def implementation_locks(names: Sequence[str] = PACKAGE_FILES) -> list[dict[str, Any]]:
    rows = []
    for name in names:
        path = PACKAGE_ROOT / name
        if not path.is_file():
            raise FileNotFoundError(path)
        rows.append({"path": name, "bytes": path.stat().st_size, "sha256": file_sha256(path)})
    return rows


def validate_locks(protocol: Mapping[str, Any]) -> None:
    if list(protocol.get("implementation_locks", [])) != implementation_locks():
        raise ValueError("Exp74 implementation changed after freeze")
