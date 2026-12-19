"""Constants and frozen rules of Experiment 72: duplicate merging in best-first search driven by ReProver.

Exp68, Exp70 and Exp71 searched with a fixed list of tactics and the authored
proof inserted at every node. Exp72 searches the way a neural prover does and
without any authored step: at every expanded node the ReProver tactic generator
(kaiyuy/leandojo-lean4-tacgen-byt5-small) proposes up to 64 tactics by beam
search, and the open node with the highest sum of tactic log-probabilities is
expanded next, as in LeanDojo's best-first prover.

Three policies run at every root.

- none   every new state becomes a node;
- text   a new state whose text key equals the key of a node already created
         anywhere in the search is not added (the earlier node is kept with
         its priority);
- both   the same with the both key (equal text and equal structure).

In every policy a new state whose both key equals that of an ancestor is
rejected. Proposals are cached per root and text key and shared by the three
policies, so states with equal keys always get the same candidates (the premise
of Theorem 1) and GPU nondeterminism cannot separate the policies. Theorem 1
covers breadth-first search; for best-first search the result is empirical.

Roots are new: a hash-ranked sample of LeanDojo Benchmark 4 (random split,
test set) without the 192 theorems of the Exp62 frame. The decision is made for
both against none. Nothing of an authored proof is used by the search.

This module uses the standard library only.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import re
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

PACKAGE_ROOT = Path(__file__).resolve().parent
MZX_ROOT = Path(os.environ.get("MZX_ROOT", PACKAGE_ROOT.parent)).resolve()
ARTIFACT_ROOT = Path(os.environ.get("EXP72_ROOT", MZX_ROOT / "artifacts/v72/reprover_best_first_r4")).resolve()
REPL_ROOT = Path(os.environ.get("EXP72_REPL_ROOT", MZX_ROOT / "artifacts/v70/structure_key_search/repl")).resolve()
MODEL_DIR = Path(os.environ.get("EXP72_MODEL_DIR", MZX_ROOT / "models/reprover_byt5_small")).resolve()
# The generator environment on gpuserver01 (the Exp67 environment is on the other server).
GENERATOR_PYTHON = Path(os.environ.get("EXP72_GENERATOR_PYTHON", MZX_ROOT / "exp72_gen_env/bin/python"))

VERSION = 1
PROTOCOL_VERSION = "experiment72-reprover-best-first-v4"
JOB_SCHEMA = "experiment72-policy-search-job-v1"
QUALIFY_SCHEMA = "experiment72-root-qualification-v1"
PROPOSAL_SCHEMA = "experiment72-proposals-v1"
RECOMPILE_SCHEMA = "experiment72-proof-recompilation-v1"
STRUCTURE_KEY_PREFIX = "exp70-structure-v1:"
BOTH_CANONICALIZER = "exp70_both_v1"

BENCHMARK_RELATIVE = Path("leandojo_benchmark_4/random/test.json")
BENCHMARK_SHA256 = "9f84ac4cbd5ea9031ab335d172e7a5b1873e4ac773721e60cb1a4cc5b4e2a0ae"
# The Exp62 fix1 results archive; its candidate frame lists the 192 theorems that are left out.
EXP62 = {
    "results_name": "experiment62_multistep_solvable_search_fix1_results.zip",
    "results_sha256": "b2960650f01811d333f0ed4beea422c00d9149eb1f5eac7c55f1333a75230f57",
    "prefix": "artifacts/v62/multistep_solvable_search_fix1/",
    "frame_rows": 192,
}
EXP70_REPL = {
    "receipt_sha256": "d49df54644afe56d2d070ea3eb4e1ac3c789fce0605c415dc040ed8b026defca",
    "files": {
        "src/Exp70Structure.lean": "013af83a53231f5c318ff7952a1320df5452700e5d39be62c45373c7e3dda2d7",
        "src/Exp70Repl.lean": "95952ead4fd6dcc6fdd4af785b3616448cb306ba07b41d707fbed9e99d179b4a",
        "lib/Exp70Structure.olean": "6f5a618841998373e6f8cceec6f7e8630827657077925c26b72a88d812dab0b4",
        "lib/Exp70Repl.olean": "7078287290e5e87d942b41cf1295c45cfc4530a82395e071228cb6182279fd16",
    },
}

REPO_URL = "https://github.com/leanprover-community/mathlib4"
REPO_COMMIT = "29dcec074de168ac2bf835a77ef68bbe069194c5"
TOOLCHAIN = "leanprover/lean4:v4.10.0-rc1"
LEAN_VERSION_MARK = "4.10.0-rc1"
LEAN_DOJO_VERSION = "4.20.0"
DEFAULT_MATHLIB_REPO = Path.home() / (
    ".cache/lean_dojo/leanprover-community-mathlib4-" + REPO_COMMIT + "/mathlib4")
MATHLIB_REPO = Path(os.environ.get("EXP72_MATHLIB_REPO", DEFAULT_MATHLIB_REPO)).expanduser()

# Roots.
SAMPLE_SEED = 720061
RANKED_CANDIDATES = 2_000      # the ranked list the qualification walks through, in order (revision 3: all)
# Revision 4: the test set has only 682 candidates (1,008 of its 2,000 theorems have no traced tactic), and
# 408 of the first 412 qualified, so 8 + 640 roots leave a margin for roots that do not open.
ROOTS = {"pilot": 8, "formal": 640}

# The generator: the model files of Exp67 (files_sha256 of its generation protocol) and beam search settings.
GENERATOR = {
    "repository": "kaiyuy/leandojo-lean4-tacgen-byt5-small",
    "revision": "67a2c53cc36186fe8539d0a342fc42c50edc68fd",
    "files_sha256": "b1f743af55edf2655c9d345c413b5efa0d8f86e5d9dbbc0607788d0847d430d2",
    "dtype": "float32",
    "num_beams": 64,
    "num_return_sequences": 64,
    "max_input_tokens": 2300,
    "max_new_tokens": 512,
    "length_penalty": 0.0,
    "do_sample": False,
    "early_stopping": False,
}
GENERATOR_BACKEND = "experiment72_generator_backend:TransformersBackend"
GENERATOR_START_TIMEOUT_SECONDS = 600
GENERATION_TIMEOUT_SECONDS = 300
# Proposals that are never run: a proof by sorry or admit, or code that leaves Lean.
BLOCKED_WORD_RE = re.compile(r"\b(?:sorry|admit)\b")
BLOCKED_SUBSTRINGS = ("run_tac", "run_cmd", "run_elab", "#eval", "#exit", "IO.Process", "IO.FS", "unsafe")
MARKS_RE = re.compile(r"</?a>")

KEYS = ("text", "struct", "both")
POLICIES = ("none", "text", "both")
POLICY_KEY = {"text": "text", "both": "both"}
PRIMARY_POLICY = "both"

# Budgets of one search. Revisions 3 and 4. Pilot 1 (1,024 calls, 300 s) solved 2 of 8 roots, one with a proof of
# two steps; 6 searches stopped at the call limit after 105 to 170 s of Lean time. Pilot 2 (2,048 calls, 600 s,
# same roots) solved the same 2 roots and no other. A larger budget did not help at these roots, so revision 3
# keeps 1,024 calls and raises the formal roots (to 640 in revision 4), for more solved roots in the same time. The Lean time
# limit stays at 600 s so that the call limit, which does not depend on the load of the server, binds.
MAX_TACTIC_INVOCATIONS = 1_024
MAX_EXPANSIONS = 256
POLICY_TIMEOUT_SECONDS = 600   # Lean time: generation, session restarts and replays are not charged
TACTIC_TIMEOUT_SECONDS = 30
MAX_SESSION_RESTARTS = 12
DOJO_INITIALIZATION_TIMEOUT_SECONDS = 1_800
WORKER_FINALIZATION_GRACE_SECONDS = 120
POLICY_WORKER_OUTER_TIMEOUT_SECONDS = (
    (1 + MAX_SESSION_RESTARTS) * DOJO_INITIALIZATION_TIMEOUT_SECONDS + 2 * POLICY_TIMEOUT_SECONDS
    + MAX_EXPANSIONS * 20 + WORKER_FINALIZATION_GRACE_SECONDS)
QUALIFY_OUTER_TIMEOUT_SECONDS = DOJO_INITIALIZATION_TIMEOUT_SECONDS + 300
RECOMPILE_TIMEOUT_SECONDS = 1_800

POLICY_ORDER_SEED = 720053
BOOTSTRAP_SEED = 720055
BOOTSTRAP_REPLICATES = 20_000
ONE_SIDED_Z = 1.6448536269514722
COVERAGE_NONINFERIORITY_MARGIN = 0.05
INFORMATION_MINIMUM_MULTISTEP_SOLVES = 60
EFFICIENCY_PAIR_FRACTION = (60, 64)
MIN_MULTISTEP = 2

GENERATED_ID_RE = re.compile(r"(?:(?:\?m\.|_uniq\.|_let_match\.|_match\.)\d+|✝\d*)")
WS_RE = re.compile(r"[ \t]+")

PACKAGE_FILES = (
    "experiment72_protocol.py",
    "experiment72_dojo.py",
    "experiment72_source.py",
    "experiment72_generator_backend.py",
    "experiment72_generator_server.py",
    "experiment72_generator_client.py",
    "preflight_generator_exp72.py",
    "build_exp72_frame.py",
    "experiment72_qualify_worker.py",
    "qualify_exp72.py",
    "freeze_exp72.py",
    "experiment72_policy_worker.py",
    "run_exp72.py",
    "recompile_exp72.py",
    "analyze_exp72.py",
    "audit_exp72.py",
    "export_exp72.py",
    "run_exp72_server_safe.sh",
    "tests/test_exp72_static.py",
    "tests/fake_pipeline/harness.py",
    "tests/fake_pipeline/lib/fakesem.py",
    "tests/fake_pipeline/lib/fakegen.py",
    "tests/fake_pipeline/lib/lean_dojo/__init__.py",
    "tests/fake_pipeline/lib/lean_dojo/interaction/__init__.py",
    "tests/fake_pipeline/lib/lean_dojo/interaction/dojo.py",
    "tests/fake_pipeline/bin/lake",
    "README_SERVER.md",
)


def file_sha256(path: str | Path, chunk_size: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(chunk_size), b""):
            digest.update(block)
    return digest.hexdigest()


def json_sha256(value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def selection_key(seed: int, *parts: object) -> str:
    raw = str(seed) + "\0" + "\0".join(map(str, parts))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def seal(value: dict[str, Any]) -> dict[str, Any]:
    value["record_sha256"] = json_sha256({k: v for k, v in value.items() if k != "record_sha256"})
    return value


def assert_sealed(value: Mapping[str, Any], label: str) -> None:
    if value.get("record_sha256") != json_sha256({k: v for k, v in value.items() if k != "record_sha256"}):
        raise ValueError(f"{label} record SHA changed")


def atomic_json_dump(value: Any, path: str | Path) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + f".{os.getpid()}.tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, target)


def atomic_jsonl_dump(rows: Iterable[Mapping[str, Any]], path: str | Path) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + f".{os.getpid()}.tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(dict(row), ensure_ascii=False, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, target)


def atomic_csv_dump(rows: list[Mapping[str, Any]], path: str | Path) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fields: list[str] = []
    for row in rows:
        fields.extend(key for key in row if key not in fields)
    temporary = target.with_name(target.name + f".{os.getpid()}.tmp")
    with temporary.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    os.replace(temporary, target)


def read_json(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def normalize_goal_text(text: Any) -> str:
    """The text48_v1 endpoint key text of Exp62 to Exp71."""
    value = str(text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    value = GENERATED_ID_RE.sub("<GEN>", value)
    return "\n".join(WS_RE.sub(" ", line.strip()) for line in value.splitlines() if line.strip())


def text_key(text: Any) -> str:
    return json_sha256({"canonicalizer": "text48_v1", "state": normalize_goal_text(text)})


def both_key(text: str, struct: str) -> str:
    return json_sha256({"canonicalizer": BOTH_CANONICALIZER, "text": text, "struct": struct})


def child_keys(text: str, struct: str) -> dict[str, str]:
    return {"text": text, "struct": struct, "both": both_key(text, struct)}


def clean_proposal(text: str) -> str:
    """A generated tactic as it is run: premise marks removed, outer white space stripped (as ReProver does)."""
    return MARKS_RE.sub("", text).strip()


def blocked(tactic: str) -> bool:
    return not tactic or bool(BLOCKED_WORD_RE.search(tactic)) or any(b in tactic for b in BLOCKED_SUBSTRINGS)


def distinct_proposals(texts: Sequence[str], scores: Sequence[float]) -> tuple[list[str], list[float]]:
    """Cleaned proposals in beam order; a repeated tactic keeps its first (highest) score."""
    out_t: list[str] = []
    out_s: list[float] = []
    for text, score in zip(texts, scores):
        tactic = clean_proposal(text)
        if tactic and tactic not in out_t:
            out_t.append(tactic)
            out_s.append(float(score))
    return out_t, out_s


def policy_order(target_id: str) -> list[str]:
    offset = int(selection_key(POLICY_ORDER_SEED, target_id)[:16], 16) % len(POLICIES)
    return [POLICIES[(offset + i) % len(POLICIES)] for i in range(len(POLICIES))]


def proof_unit_id(target_id: str, proof: Sequence[str]) -> str:
    return json_sha256(["proof", target_id, list(proof)])[:24]


def proposal_path(root: Path, stage: str, target_id: str, key: str) -> Path:
    return Path(root) / stage / "proposals" / target_id / f"{key}.json"


def wilson_upper(successes: int, n: int, z: float = ONE_SIDED_Z) -> float:
    if n <= 0:
        raise ValueError("Wilson interval requires a positive denominator")
    p = successes / n
    denominator = 1.0 + z * z / n
    center = p + z * z / (2.0 * n)
    radius = z * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n))
    return (center + radius) / denominator


def wilson_interval(successes: int, n: int, z: float = 1.959963984540054) -> list[float]:
    if n <= 0:
        return [0.0, 1.0]
    p = successes / n
    denominator = 1.0 + z * z / n
    center = (p + z * z / (2 * n)) / denominator
    radius = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    return [max(0.0, center - radius), min(1.0, center + radius)]


def required_count(n: int, fraction: tuple[int, int]) -> int:
    return -(-n * fraction[0] // fraction[1])


def implementation_locks() -> list[dict[str, Any]]:
    return [{"path": name, "bytes": (PACKAGE_ROOT / name).stat().st_size, "sha256": file_sha256(PACKAGE_ROOT / name)}
            for name in PACKAGE_FILES]


def validate_implementation_locks(locks: Sequence[Mapping[str, Any]]) -> None:
    for row in locks:
        path = PACKAGE_ROOT / str(row["path"])
        if not path.is_file() or file_sha256(path) != row["sha256"]:
            raise ValueError(f"Exp72 implementation changed after freezing: {path}")


def find_archive(name: str, explicit: str | None = None) -> Path:
    candidates = [Path(explicit)] if explicit else [MZX_ROOT / "exports" / name, MZX_ROOT / name]
    for path in candidates:
        if path.is_file():
            return path.resolve()
    raise FileNotFoundError(f"{name} not found; tried {candidates}")


def repl_paths(root: Path | None = None) -> dict[str, Path]:
    base = Path(root) if root is not None else REPL_ROOT
    return {"base": base, "src": base / "src", "lib": base / "lib", "receipt": base / "receipt.json"}


def validate_repl(root: Path | None = None) -> dict[str, Any]:
    """The Exp70 REPL build, after checking its receipt and every built file against the recorded SHA-256."""
    paths = repl_paths(root)
    if file_sha256(paths["receipt"]) != EXP70_REPL["receipt_sha256"]:
        raise ValueError(f"{paths['receipt']} is not the receipt of the Exp70 REPL build")
    receipt = read_json(paths["receipt"])
    assert_sealed(receipt, "Exp70 REPL receipt")
    if receipt.get("selftests_passed") is not True:
        raise ValueError("the Exp70 REPL did not pass its self-tests")
    recorded = {row["path"]: row["sha256"] for row in receipt["files"]}
    if recorded != EXP70_REPL["files"]:
        raise ValueError("the Exp70 REPL receipt lists other files")
    for name, sha in recorded.items():
        path = paths["base"] / name
        if not path.is_file() or file_sha256(path) != sha:
            raise ValueError(f"the Exp70 REPL changed after it was built: {path}")
    return receipt


def model_files(path: Path) -> dict[str, Any]:
    """SHA-256 of every file of a downloaded model (the rule of Exp67: the .cache folder is skipped)."""
    files = []
    for item in sorted(Path(path).rglob("*")):
        if not item.is_file():
            continue
        relative = item.relative_to(path).as_posix()
        if relative.startswith(".cache/"):
            continue
        files.append({"path": relative, "bytes": item.stat().st_size, "sha256": file_sha256(item)})
    return {"files": files, "files_sha256": json_sha256(files)}
