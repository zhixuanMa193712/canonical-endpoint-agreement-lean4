"""Protocol primitives for Experiment 69, the one-step continuation test of the state keys.

The pruning argument of the manuscript needs a state key that respects tactic execution: when
two states have the same key, one more tactic should succeed on both or fail on both, and when
it succeeds the two results should again have the same key. Exp69 tests this for the textual
key and the structural key on pairs of states that one of the keys merges.

* Pairs. At every root of Exp65 and Exp66 (the 23 programs, fix1) and Exp67 (the two models),
  two different branches that succeed strictly, leave goals and change the state form a pair
  when their endpoints agree under the textual or the structural key. Pairs that agree under
  one key only are all kept; pairs that agree under both are a seeded sample of at most 2,000.
* Continuations. From the state of each branch of a pair, the same tactics are executed: the 23
  programs; 16 samples of BFS-Prover-V2 drawn at the state of the first branch of the pair's
  key group (the anchor); and, for every accessible hypothesis name of the states of that
  group, `exact n`, `clear n` and `revert n`.
* Violation. A pair violates a key when some continuation succeeds on one side only, or
  succeeds on both and the two results differ under that key.

The key that the manuscript proposes (the structural record plus the names of accessible
hypotheses, with instance arguments replaced by their class) is computed for every state by
the same Lean program and analysed with the same data as a prespecified secondary key.

Correction fix1. In the first pilot (artifact root artifacts/v69/key_continuation, kept as it is),
two of 5,434 continuations gave a different outcome when the members and the continuations ran
in the reverse order, so the pilot did not pass its gate. The worker had restored only part of
the saved state between continuations (Lean's `saveState` keeps the name generator and the
caches). Version 2 of the worker restores the whole Core and Meta state before every
continuation, so each one sees exactly what the first one saw. Nothing else changes: the frame
is rebuilt and must be byte for byte the frame of the first root, and the rules, the keys, the
continuation groups and the analysis are those of the first root.

Everything here uses the standard library only.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import uuid
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

PACKAGE_ROOT = Path(__file__).resolve().parent
MZX_ROOT = Path(os.environ.get("MZX_ROOT", PACKAGE_ROOT.parent)).resolve()
ARTIFACT_ROOT = Path(os.environ.get("EXP69_ROOT", MZX_ROOT / "artifacts/v69/key_continuation_fix1")).resolve()
MODEL_ROOT = Path(os.environ.get("EXP67_MODELS", MZX_ROOT / "models")).resolve()

VERSION = 1
PROTOCOL_VERSION = "experiment69-key-continuation-fix1"
ROW_SCHEMA = "experiment69-chunk-row-v1"
WORKER_VERSION = "experiment69-continuation-worker-v2"
# The first root, whose pilot found the order effect; its frame files must be reproduced exactly.
PREDECESSOR = {
    "artifact_root": "artifacts/v69/key_continuation",
    "pilot_design_sha256": "fbd461cfd9841a6396e89ebf2a1bf08e727e62028ef560f84a6ea9df6af157b0",
    "pilot_result": "pilot_go false: 2 of 5,434 continuations differed between the forward and the reverse run",
    "frame_files": {
        "roots_pilot.jsonl": "d72e127f8c3c796f02d259c635a786f4b4833de881f5a418750b7bc881920ed1",
        "pairs_pilot.jsonl": "d0b7d0df29abc453a74586c9ea95a367c2d8301e4d67a839c4fe821da75d8342",
        "anchors_pilot.jsonl": "c2e9945dd9d61b469cc92c693386d4bfe5229390f9d526ea4f482f07f531f262",
        "roots_formal.jsonl": "acdbc9bf78ce5515eb9b7f720f025ed73498c1dee8de92a36f755b8728131a63",
        "pairs_formal.jsonl": "79508625736c6ea079096ee45d0263f15e1916bfd6f1786f0215d4ea1b99ebe2",
        "anchors_formal.jsonl": "84a8c2a66e7d11007a2d2663a1308483170f4764e7324318c946165d1c27d4d4",
    },
}
LEAN_FILE_NAME = "Experiment69ContinuationWorker.lean"
TARGET_TOOLCHAIN = "leanprover/lean4:v4.27.0"
# The Exp69 worker is the Exp65 measurement program, version 2 (0412ad1a...), with the continue
# mode appended: its first V2_PREFIX_CHARACTERS characters are the version 2 text before `main`.
EXP65_V2_SHA256 = "0412ad1a87c8cf5a3ef5fd7936e866fab3a82b089e1ecdb7b0baf65592e67c76"
V2_PREFIX_CHARACTERS = 32449
V2_PREFIX_SHA256 = "4eaa547265161727b23f79eeb7e42680b2cde141ad862dca7f002ca51b3148f1"

# The three result archives the pairs come from (exports in MZX/exports or MZX).
ARCHIVES = {
    "exp65": {"name": "experiment65_strict_reexecution_fix1_results.zip",
              "sha256": "25daf258722e2a6b73dd91aa33ae3577fca28d79e0636e641073d3863a3addf8",
              "prefix": "artifacts/v65/strict_reexecution_fix1/"},
    "exp66": {"name": "experiment66_intermediate_roots_fix1_results.zip",
              "sha256": "479ccd00d59613f3a7379a5e9e375e2035313ab0c033d4e154abfcd9401c7f63",
              "prefix": "artifacts/v66/intermediate_roots_fix1/"},
    "exp67": {"name": "experiment67_model_candidates_results.zip",
              "sha256": "fc117474145ff99c2a47f5f603a879cc43691c2a55356f3379d4b16ece563550",
              "prefix": "artifacts/v67/model_candidates/"},
}
MODELS_67 = ("bfs_prover_v2_7b", "reprover_byt5_small")
SOURCES = ("panel",) + MODELS_67
STAGES = ("pilot", "formal")
KEYS = ("text", "struct")
SECONDARY_KEY = "named"
CLASSES = ("text_only", "struct_only", "both")
CLASS_KEYS = {"text_only": ("text",), "struct_only": ("struct",), "both": ("text", "struct")}
BOTH_SAMPLE_MAX = 2000
SAMPLE_SEED = 690069

# The 23 argument-free programs of Exp65, in their frozen order.
PROGRAMS = ("rfl", "assumption", "trivial", "contradiction", "simp", "simpa", "simp_all", "aesop", "aesop?",
            "norm_num", "omega", "linarith", "nlinarith", "ring", "ring_nf", "positivity", "decide",
            "native_decide", "constructor", "ext", "fun_prop", "solve_by_elim", "exact?")
PROBES = ("exact {}", "clear {}", "revert {}")
GROUPS = ("programs", "model", "names")

# Generation at the anchors (BFS-Prover-V2, as in Exp67, 16 samples).
GENERATION_MODEL = "bfs_prover_v2_7b"
GENERATION_SPEC = {"repository": "ByteDance-Seed/BFS-Prover-V2-7B", "architecture": "causal",
                   "dtype": "bfloat16", "prompt_suffix": ":::", "max_new_tokens": 128}
SAMPLES_PER_ANCHOR = 16
SAMPLING = {"do_sample": True, "temperature": 1.0, "top_p": 0.95, "top_k": 0, "repetition_penalty": 1.0}
GENERATION_SEED = 690067
BLOCKED_SUBSTRINGS = ("run_tac", "run_cmd", "run_elab", "#eval", "#exit", "IO.Process", "IO.FS", "unsafe")

# Execution.
REPLAY_CHUNK = 32
CONTINUATION_CHUNK = 8
DEFAULT_JOBS = 12
REPLAY_TIMEOUT = 3600
CONTINUATION_TIMEOUT = 7200
CONFIRM_TIMEOUT = 3600
KILLED_RETURN_CODES = {137, 139, 134}
CONFIRM_PER_CELL = 40
CONFIRM_SEED = 690071
WILSON_Z = 1.959963984540054


def sub_batches(prompt_tokens: int) -> list[int]:
    """The 16 samples of an anchor in one batch, or two of 8 for long prompts (as in Exp67)."""
    return [16] if prompt_tokens <= 2048 else [8, 8]


def sample_seed(anchor_id: str, batch: int) -> int:
    return int(json_sha256([GENERATION_SEED, GENERATION_MODEL, anchor_id, batch])[:8], 16)


def prompt_for(state: str) -> str:
    return state + GENERATION_SPEC["prompt_suffix"]


def candidate_key(text: str) -> str:
    return " ".join(text.split())


def model_continuations(samples: Sequence[Mapping[str, Any]]) -> list[str]:
    """Distinct sampled tactics in first-sampled order; empty and blocked texts are dropped."""
    out: list[str] = []
    for s in samples:
        text = candidate_key(str(s.get("text") or ""))
        if not text or any(b in text for b in BLOCKED_SUBSTRINGS) or text in out:
            continue
        out.append(text)
    return out


def probe_tactics(names: Iterable[str]) -> list[str]:
    return [p.format(n) for n in sorted(set(names)) for p in PROBES]


# ---------------------------------------------------------------------------
# Keys (the canonicalizers of Exp65 to Exp67, unchanged)

GENERATED_ID_RE = re.compile(r"(?:(?:\?m\.|_uniq\.|_let_match\.|_match\.)\d+|✝\d*)")
WS_RE = re.compile(r"[ \t]+")


def normalize_text(value: Any) -> str:
    """kappa_text as defined in the manuscript (the Exp49 implementation)."""
    s = str(value or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    s = GENERATED_ID_RE.sub("<GEN>", s)
    return "\n".join(WS_RE.sub(" ", line.strip()) for line in s.splitlines() if line.strip())


def text_sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def endpoint_keys(raw_state: str, struct_state: str, named_state: str | None, goal_count: int) -> dict[str, Any]:
    """The keys of one state, defined as in Exp67 (key_text, key_struct) plus key_named."""
    text_state = normalize_text(raw_state)
    out = {
        "goal_count": goal_count,
        "raw_state_sha256": text_sha256(raw_state),
        "key_text": json_sha256(["text", text_sha256(text_state), goal_count]),
        "key_struct": json_sha256(["struct", text_sha256(struct_state), goal_count]),
    }
    if named_state is not None:
        out["key_named"] = json_sha256(["named", text_sha256(named_state), goal_count])
    return out


def tactic_head(tactic: str) -> str:
    s = tactic.strip()
    if not s:
        return "<empty>"
    return re.split(r"[\s\[({|;]+", s, maxsplit=1)[0] or "<empty>"


def step_ok(step: Mapping[str, Any]) -> bool:
    """The strict rule of Exp65 for one step, as the Lean program applies it (StepRecord.strictOk)."""
    if step.get("parseOk") is not True or step.get("threw") is not False or step.get("goalCount") is None:
        return False
    if int(step.get("errorMessages") or 0) != 0:
        return False
    if step.get("proofHasSorry") is not False or step.get("selfReference") is not False \
            or step.get("recursiveSelfUse") is not False:
        return False
    return int(step["goalCount"]) != 0 or step.get("kernelOk") is True


def pair_class(a: Mapping[str, Any], b: Mapping[str, Any]) -> str | None:
    text, struct = a["key_text"] == b["key_text"], a["key_struct"] == b["key_struct"]
    if text and struct:
        return "both"
    if text:
        return "text_only"
    if struct:
        return "struct_only"
    return None


def wilson(successes: int, n: int, z: float = WILSON_Z) -> list[float] | None:
    if n <= 0:
        return None
    p = successes / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return [max(0.0, centre - half), min(1.0, centre + half)]


# ---------------------------------------------------------------------------
# Hashing and files


def file_sha256(path: str | Path, chunk_size: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(chunk_size), b""):
            digest.update(block)
    return digest.hexdigest()


def json_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def json_sha256(value: Any) -> str:
    return hashlib.sha256(json_bytes(value)).hexdigest()


def seal(value: dict[str, Any]) -> dict[str, Any]:
    body = {k: v for k, v in value.items() if k != "record_sha256"}
    return {**body, "record_sha256": json_sha256(body)}


def assert_sealed(value: Mapping[str, Any], label: str) -> None:
    body = {k: v for k, v in value.items() if k != "record_sha256"}
    if value.get("record_sha256") != json_sha256(body):
        raise ValueError(f"{label} seal mismatch")


def read_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def atomic_write_text(path: str | Path, text: str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + f".{os.getpid()}.{uuid.uuid4().hex}.tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, target)


def atomic_json_dump(value: Any, path: str | Path) -> None:
    atomic_write_text(path, json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def atomic_jsonl_dump(rows: Iterable[Mapping[str, Any]], path: str | Path) -> None:
    atomic_write_text(path, "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows))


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
    return (Path(root) / "content_store" / category / sha[:2] / f"{sha}.txt").read_text(encoding="utf-8")


def safe_slug(slug: str) -> str:
    value = slug.replace("/", "__")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+__[A-Za-z0-9_.-]+", value):
        raise ValueError(f"unsafe GitHub slug: {slug}")
    return value


def root_file(root_id: str) -> str:
    return root_id.replace(":", "__")


def find_archive(source: str, explicit: str | None = None) -> Path:
    spec = ARCHIVES[source]
    candidates = [Path(explicit)] if explicit else [MZX_ROOT / "exports" / spec["name"], MZX_ROOT / spec["name"]]
    for path in candidates:
        if path.is_file():
            if file_sha256(path) != spec["sha256"]:
                raise ValueError(f"{spec['name']} is not the archive frozen for Exp69: {path}")
            return path.resolve()
    raise FileNotFoundError(f"{spec['name']} not found; tried {[str(c) for c in candidates]}")


PACKAGE_FILES = (
    "experiment69_protocol.py",
    "Experiment69ContinuationWorker.lean",
    "experiment69_worker.py",
    "experiment69_runner.py",
    "build_exp69_frame.py",
    "replay_exp69.py",
    "generate_exp69.py",
    "freeze_exp69.py",
    "run_exp69.py",
    "confirm_exp69.py",
    "analyze_exp69.py",
    "audit_exp69.py",
    "export_exp69.py",
    "run_exp69_server_safe.sh",
    "tests/ContinuationCases.lean",
    "tests/lean-toolchain",
    "tests/run_continuation_cases.py",
    "tests/continuation_cases_expected.json",
    "tests/test_exp69_static.py",
    "tests/pipeline_test.py",
    "README_SERVER.md",
)


def implementation_locks(names: Sequence[str] = PACKAGE_FILES) -> list[dict[str, Any]]:
    rows = []
    for name in names:
        path = PACKAGE_ROOT / name
        if not path.is_file():
            raise FileNotFoundError(path)
        rows.append({"path": name, "bytes": path.stat().st_size, "sha256": file_sha256(path)})
    return rows


def validate_locks(locks: Sequence[Mapping[str, Any]]) -> None:
    if list(locks) != implementation_locks():
        raise ValueError("Exp69 implementation changed after freeze")


def v2_prefix_sha256(path: Path | None = None) -> str:
    """SHA-256 of the part of the Exp69 worker that must be the version 2 measurement program."""
    text = (path or PACKAGE_ROOT / LEAN_FILE_NAME).read_text(encoding="utf-8")
    return text_sha256(text[:V2_PREFIX_CHARACTERS])
