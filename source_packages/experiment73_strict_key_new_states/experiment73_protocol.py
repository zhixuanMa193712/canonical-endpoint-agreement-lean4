"""Protocol primitives for Experiment 73: the strict comparison tested on new states.

Exp69 found that neither printed text nor the structural record alone is safe, and proposed to
require both. All its failures under both comparisons were differences in the numbering of
internal names, which the text normalization of the manuscript does not remove, and the
classification of failures as idle steps or numbering differences was made after the data were
seen. Exp73 tests the proposal prospectively.

* Corrected text key. Internal names (?m.N, ?u.N, _uniq.N, _fvar.N, _let_match.N, _match.N,
  _auxLemma.N, _proof_N and the superscripts after a hygiene mark) are renumbered in order of
  first occurrence, one sequence per kind, instead of being merged into one token. White space
  is handled as before. Two states with the same internal names in the same pattern print the
  same; two states whose names differ in pattern still differ.
* Strict comparison. Two states are equal when their corrected texts are equal and their
  structural records are equal.
* New states. Theorems of the 32 strict-frame repositories that no earlier experiment used, in
  the hash order of Exp63, 16 per repository (fewer where a repository has fewer), and one step
  from the middle of each of their proofs, chosen by the rules of Exp66.
* Candidates at each state. The 23 programs of Exp65 and 64 samples of BFS-Prover-V2 (Exp67
  settings). Pairs of successful candidates that reach the same changed state with goals left
  are sampled per state: at most 8 equal under the strict comparison, and at most 4 each equal
  in corrected text only or in structure only (for the comparison with Exp69).
* Next tactics. As in Exp69: the 23 programs, 16 samples of BFS-Prover-V2 at the anchor state
  of the pair's group, and exact/clear/revert for every accessible hypothesis name of the group.
* Failure. A next tactic succeeds on one state only, or succeeds on both with results that the
  comparison distinguishes. Idle steps (Definition 2 of the manuscript: a tactic that succeeds
  on one state only and leaves that state equal to where it started) are counted separately,
  as fixed here before the data.

The Lean program is the Exp69 continuation worker, version 2, unchanged (SHA-256 2be565b1...).
Steps of more than one tactic are executed as one parenthesized tactic sequence, so the program
needs no change; the pilot checks on real Lean that this gives the same states as executing
the tactics one after the other.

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
ARTIFACT_ROOT = Path(os.environ.get("EXP73_ROOT", MZX_ROOT / "artifacts/v73/strict_key_new_states")).resolve()
# The checkouts of the 36 Exp65 repositories (its first root holds the checkout map).
EXP65_ROOT = Path(os.environ.get("EXP65_ROOT", MZX_ROOT / "artifacts/v65/strict_reexecution")).resolve()
MODEL_ROOT = Path(os.environ.get("EXP73_MODELS", MZX_ROOT / "models")).resolve()

VERSION = 1
PROTOCOL_VERSION = "experiment73-strict-key-new-states-v1"
ROW_SCHEMA = "experiment73-job-row-v1"
WORKER_VERSION = "experiment69-continuation-worker-v2"
LEAN_FILE_NAME = "Experiment69ContinuationWorker.lean"
LEAN_WORKER_SHA256 = "2be565b10fdfd06b9c217c848354726bcc33d18ee6a1bea961c66b62eb0453cc"
TARGET_TOOLCHAIN = "leanprover/lean4:v4.27.0"
# The Exp69 worker is the Exp65 measurement program, version 2, with the continue mode appended.
V2_PREFIX_CHARACTERS = 32449
V2_PREFIX_SHA256 = "4eaa547265161727b23f79eeb7e42680b2cde141ad862dca7f002ca51b3148f1"

# Result archives read here (exports in MZX/exports or MZX), checked by SHA-256.
ARCHIVES = {
    "exp63": {"name": "experiment63_strict_v427_recruitment_results.zip",
              "sha256": "227f649021399d1c994d0d0bc00e02103cc0e30188256c15f4ed75cd63fa02fd",
              "prefix": "artifacts/v63/strict_v427_recruitment/"},
    "exp65": {"name": "experiment65_strict_reexecution_results.zip",
              "sha256": "f6dd091aa76f7119dea34153fe170754eac1c6bd97c7443bdccea9a4297d1d7f",
              "prefix": "artifacts/v65/strict_reexecution/"},
    "exp65_fix1": {"name": "experiment65_strict_reexecution_fix1_results.zip",
                   "sha256": "25daf258722e2a6b73dd91aa33ae3577fca28d79e0636e641073d3863a3addf8",
                   "prefix": "artifacts/v65/strict_reexecution_fix1/"},
    "exp66_fix1": {"name": "experiment66_intermediate_roots_fix1_results.zip",
                   "sha256": "479ccd00d59613f3a7379a5e9e375e2035313ab0c033d4e154abfcd9401c7f63",
                   "prefix": "artifacts/v66/intermediate_roots_fix1/"},
    "exp69_fix1": {"name": "experiment69_key_continuation_fix1_results.zip",
                   "sha256": "f64ec3c65045fdd343061c4e7b748f9240d6d21dbbfdb13239a64da08da7d54d",
                   "prefix": "artifacts/v69/key_continuation_fix1/"},
}
FRAME = "strict_frame"
EXPECTED_REPOSITORIES = {"case_series": 4, "strict_frame": 32}
STAGES = ("pilot", "formal")

# ---------------------------------------------------------------------------
# Roots

START_RANK_SEED = 630002          # the hash order of Exp63 (its REPLAY_ROOT_SEED)
STARTS_PER_REPOSITORY = 16        # formal default; may be raised to at most 24 before the formal freeze
MAX_STARTS_PER_REPOSITORY = 24
PILOT_REPOSITORIES = 8            # the 8 repositories with the most unused theorems
PILOT_STARTS = 2                  # their first 2 qualified theorems are the pilot (not formal)
MIDDLE_ATTEMPTS = 3               # middle steps tried per theorem, in the Exp66 order


def selection_key(seed: int, *parts: object) -> str:
    """The selection key of Exp63 and Exp64."""
    return hashlib.sha256((str(seed) + "\0" + "\0".join(str(p) for p in parts)).encode("utf-8")).hexdigest()


def root_file(root_id: str) -> str:
    return root_id.replace(":", "__").replace("/", "__")


# ---------------------------------------------------------------------------
# Candidates and generation (BFS-Prover-V2, as in Exp67 and Exp69)

PROGRAMS = ("rfl", "assumption", "trivial", "contradiction", "simp", "simpa", "simp_all", "aesop", "aesop?",
            "norm_num", "omega", "linarith", "nlinarith", "ring", "ring_nf", "positivity", "decide",
            "native_decide", "constructor", "ext", "fun_prop", "solve_by_elim", "exact?")
PROBES = ("exact {}", "clear {}", "revert {}")
GROUPS = ("programs", "model", "names")
GENERATION_MODEL = "bfs_prover_v2_7b"
GENERATION_SPEC = {"repository": "ByteDance-Seed/BFS-Prover-V2-7B", "architecture": "causal",
                   "dtype": "bfloat16", "prompt_suffix": ":::", "max_new_tokens": 128,
                   # the model files of Exp67 and Exp69 (files_sha256 of their generation receipts)
                   "files_sha256": "995a6f8929f07a68e8a4c22660d1107bb28b2b9c3ccd3d3c74b7b47564a1336a"}
SAMPLING = {"do_sample": True, "temperature": 1.0, "top_p": 0.95, "top_k": 0, "repetition_penalty": 1.0}
SAMPLES_PER_ROOT = 64
SAMPLES_PER_ANCHOR = 16
ROOT_GENERATION_SEED = 730067
ANCHOR_GENERATION_SEED = 730069
BLOCKED_SUBSTRINGS = ("run_tac", "run_cmd", "run_elab", "#eval", "#exit", "IO.Process", "IO.FS", "unsafe")


def root_sub_batches(prompt_tokens: int) -> list[int]:
    """The 64 samples of a root (the causal rule of Exp67)."""
    size = 32 if prompt_tokens <= 1024 else 16 if prompt_tokens <= 2048 else 8
    return [size] * (SAMPLES_PER_ROOT // size)


def anchor_sub_batches(prompt_tokens: int) -> list[int]:
    """The 16 samples of an anchor (the rule of Exp69)."""
    return [16] if prompt_tokens <= 2048 else [8, 8]


def sample_seed(kind: str, item_id: str, batch: int) -> int:
    seed = ROOT_GENERATION_SEED if kind == "roots" else ANCHOR_GENERATION_SEED
    return int(json_sha256([seed, GENERATION_MODEL, item_id, batch])[:8], 16)


def prompt_for(state: str) -> str:
    return state + GENERATION_SPEC["prompt_suffix"]


def candidate_key(text: str) -> str:
    return " ".join(text.split())


def model_tactics(samples: Sequence[Mapping[str, Any]]) -> list[str]:
    """Distinct sampled tactics in first-sampled order; empty and blocked texts are dropped."""
    out: list[str] = []
    for s in samples:
        text = candidate_key(str(s.get("text") or ""))
        if not text or any(b in text for b in BLOCKED_SUBSTRINGS) or text in out:
            continue
        out.append(text)
    return out


def root_candidates(samples: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The candidates of a root: the 23 programs, then the distinct samples that are not a program."""
    sampled = model_tactics(samples)
    out = [{"index": i, "tactic": t, "sources": ["panel"] + (["bfs"] if t in sampled else [])}
           for i, t in enumerate(PROGRAMS)]
    for t in sampled:
        if t not in PROGRAMS:
            out.append({"index": len(out), "tactic": t, "sources": ["bfs"]})
    return out


def probe_tactics(names: Iterable[str]) -> list[str]:
    return [p.format(n) for n in sorted(set(names)) for p in PROBES]


def compose(tactics: Sequence[str]) -> str:
    """One tactic that runs the given tactics one after the other.

    A single tactic is returned unchanged. Each part is closed by a new line before its
    parenthesis, so that a trailing comment cannot swallow the rest.
    """
    if len(tactics) == 1:
        return tactics[0]
    return "(" + "; ".join("(" + t + "\n)" for t in tactics) + ")"


# ---------------------------------------------------------------------------
# Keys

GENERATED_ID_RE = re.compile(r"(?:(?:\?m\.|_uniq\.|_let_match\.|_match\.)\d+|✝\d*)")
WS_RE = re.compile(r"[ \t]+")
INTERNAL_NAME_RE = re.compile(
    r"(\?m\.|\?u\.|_uniq\.|_fvar\.|_let_match\.|_match\.|_auxLemma\.)([0-9]+)|(_proof_)([0-9]+)|✝([⁰¹²³⁴⁵⁶⁷⁸⁹]*)")


def normalize_text_exp69(value: Any) -> str:
    """kappa_text of the manuscript (the Exp49 implementation, used in Exp65 to Exp69)."""
    s = str(value or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    s = GENERATED_ID_RE.sub("<GEN>", s)
    return "\n".join(WS_RE.sub(" ", line.strip()) for line in s.splitlines() if line.strip())


def normalize_text(value: Any) -> str:
    """The corrected text normalization: internal names renumbered in order of first occurrence."""
    s = str(value or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    numbers: dict[tuple[str, str], int] = {}
    counters: dict[str, int] = {}

    def renumber(m: re.Match) -> str:
        if m.group(1) is not None:
            kind, ident = m.group(1), m.group(2)
        elif m.group(3) is not None:
            kind, ident = m.group(3), m.group(4)
        else:
            kind, ident = "✝", m.group(5)
        if (kind, ident) not in numbers:
            counters[kind] = counters.get(kind, 0) + 1
            numbers[(kind, ident)] = counters[kind]
        return f"{kind}#{numbers[(kind, ident)]}"

    s = INTERNAL_NAME_RE.sub(renumber, s)
    return "\n".join(WS_RE.sub(" ", line.strip()) for line in s.splitlines() if line.strip())


def text_sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def endpoint_keys(raw_state: str, struct_state: str, named_state: str | None, goal_count: int) -> dict[str, Any]:
    """The keys of one state. key_text69 is the textual key of Exp65 to Exp69 (same formula)."""
    key_text = json_sha256(["text_c", text_sha256(normalize_text(raw_state)), goal_count])
    key_struct = json_sha256(["struct", text_sha256(struct_state), goal_count])
    out = {
        "goal_count": goal_count,
        "raw_state_sha256": text_sha256(raw_state),
        "struct_state_sha256": text_sha256(struct_state),
        "key_text": key_text,
        "key_text69": json_sha256(["text", text_sha256(normalize_text_exp69(raw_state)), goal_count]),
        "key_struct": key_struct,
        "key_strict": json_sha256(["strict", key_text, key_struct]),
    }
    if named_state is not None:
        out["key_named"] = json_sha256(["named", text_sha256(named_state), goal_count])
    return out


# The comparisons. A pair is tested under the comparisons that count it as a duplicate pair.
COMPARISONS = {"strict": "key_strict", "text": "key_text", "struct": "key_struct", "text69": "key_text69",
               "named": "key_named"}
CLASSES = ("strict", "text_only", "struct_only")
CLASS_KEY = {"strict": "key_strict", "text_only": "key_text", "struct_only": "key_struct"}
TESTED = {"strict": ("strict", "text", "struct", "text69"), "text_only": ("text", "text69"),
          "struct_only": ("struct",)}


def pair_class(a: Mapping[str, Any], b: Mapping[str, Any]) -> str | None:
    text, struct = a["key_text"] == b["key_text"], a["key_struct"] == b["key_struct"]
    if text and struct:
        return "strict"
    if text:
        return "text_only"
    if struct:
        return "struct_only"
    return None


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


# ---------------------------------------------------------------------------
# Pairs, follow-ups and the decision

PAIR_SEED = 730073
PAIRS_PER_ROOT = {"strict": 8, "text_only": 4, "struct_only": 4}
TWOSTEP_ITEMS = 300
TWOSTEP_SEED = 730075
PUSH_ITEMS = 300
PUSH_SEED = 730077
PUSH_LEVEL2_PER_ITEM = 4
CONFIRM_PER_CELL = 40
CONFIRM_SEED = 730079
BOOTSTRAP_SEED = 730171
BOOTSTRAP_REPLICATES = 10_000
FAIL_SHARE_MAX = 0.01
INFORMATION_MIN_STATES = 300
ONE_SIDED_Z = 1.6448536269514722
WILSON_Z = 1.959963984540054

# Execution.
MEASURE_CHUNK = 32
CONTINUATION_CHUNK = 8
DEFAULT_JOBS = 12
QUALIFY_TIMEOUT = 1800
MEASURE_TIMEOUT = 3600
CONTINUATION_TIMEOUT = 7200
CONFIRM_TIMEOUT = 3600
KILLED_RETURN_CODES = {137, 139, 134}


def wilson(successes: int, n: int, z: float = WILSON_Z) -> list[float] | None:
    if n <= 0:
        return None
    p = successes / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return [max(0.0, centre - half), min(1.0, centre + half)]


def wilson_upper_one_sided(successes: int, n: int) -> float | None:
    """The one-sided 95% upper Wilson bound."""
    interval = wilson(successes, n, ONE_SIDED_Z)
    return None if interval is None else interval[1]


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


def write_once_jsonl(rows: list[Mapping[str, Any]], path: str | Path, label: str) -> None:
    """Write a list once; a later call must produce exactly the same list."""
    target = Path(path)
    text = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows)
    if target.exists():
        if target.read_text(encoding="utf-8") != text:
            raise ValueError(f"{label} changed: {target}")
        return
    atomic_write_text(target, text)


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


def find_archive(source: str, explicit: str | None = None) -> Path:
    spec = ARCHIVES[source]
    candidates = [Path(explicit)] if explicit else [MZX_ROOT / "exports" / spec["name"], MZX_ROOT / spec["name"]]
    for path in candidates:
        if path.is_file():
            if file_sha256(path) != spec["sha256"]:
                raise ValueError(f"{spec['name']} is not the archive frozen for Exp73: {path}")
            return path.resolve()
    raise FileNotFoundError(f"{spec['name']} not found; tried {[str(c) for c in candidates]}")


def sealed_receipt(path: Path, label: str, files: Iterable[str] = ()) -> dict[str, Any]:
    """Read a sealed receipt and check the files it lists (paths relative to its folder)."""
    value = read_json(path)
    assert_sealed(value, label)
    for name, sha in (value.get("files") or {}).items():
        if name in files or not files:
            if file_sha256(path.parent / name) != sha:
                raise ValueError(f"{label}: {name} changed after it was written")
    return value


ROOT_FIELDS = ("root_id", "slug", "commit", "file_path", "source_file_sha256", "decl_name", "theorem_id",
               "target_pos", "target_end_pos", "project")

PACKAGE_FILES = (
    "experiment73_protocol.py",
    "Experiment69ContinuationWorker.lean",
    "experiment73_worker.py",
    "experiment73_runner.py",
    "verify_exp73_checkouts.py",
    "build_exp73_pool.py",
    "qualify_exp73.py",
    "freeze_exp73_roots.py",
    "generate_exp73.py",
    "measure_exp73.py",
    "build_exp73_pairs.py",
    "freeze_exp73.py",
    "run_exp73.py",
    "confirm_exp73.py",
    "followup_exp73.py",
    "analyze_exp73.py",
    "audit_exp73.py",
    "export_exp73.py",
    "run_exp73_server_safe.sh",
    "run_exp73_chain.sh",
    "tests/ContinuationCases.lean",
    "tests/lean-toolchain",
    "tests/run_continuation_cases.py",
    "tests/continuation_cases_expected.json",
    "tests/run_prefix_cases.py",
    "tests/test_exp73_static.py",
    "tests/fake_pipeline/harness.py",
    "tests/fake_pipeline/fakesem.py",
    "tests/fake_pipeline/bin/lake",
    "tests/fake_pipeline/fakepy.py",
    "tests/fake_pipeline/chain_test.py",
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
        raise ValueError("Exp73 implementation changed after freeze")


def v2_prefix_sha256(path: Path | None = None) -> str:
    text = (path or PACKAGE_ROOT / LEAN_FILE_NAME).read_text(encoding="utf-8")
    return text_sha256(text[:V2_PREFIX_CHARACTERS])
