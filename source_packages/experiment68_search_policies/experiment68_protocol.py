"""Constants and frozen rules of Experiment 68: search policies in real LeanDojo proof search.

Exp68 repeats the search of Exp62 (fix1) in the same environment (mathlib4
commit 29dcec07, Lean v4.10.0-rc1, LeanDojo 4.20.0) with the same candidate
panels, witness injection, search order and budgets, and adds three things:

- global_merge, run live: a branch is kept only the first time its endpoint key
  appears anywhere in the search (Exp62 only replayed it offline);
- random_representative: among the children of one node that share an
  endpoint key, a random one is kept instead of the first, a direct test of
  whether the key can stand for the state;
- recompilation: every proof found is written back into its source file and
  compiled with Lean, and a theorem counts as solved only if that succeeds.

The roots are the 64 confirmation roots of Exp62 and the 29 confirmation roots
that passed Exp62 qualification but were not used. The endpoint key is the
text key of Exp62 (text48_v1). A structural key is not used.

This module imports nothing from the Exp62 package; the shared primitives are
copied here and checked against Exp62 by the static tests.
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
ARTIFACT_ROOT = Path(os.environ.get("EXP68_ROOT", MZX_ROOT / "artifacts/v68/search_policies")).resolve()

VERSION = 1
PROTOCOL_VERSION = "experiment68-search-policies-v1"
QUALIFICATION_SCHEMA = "experiment68-replay-qualification-v1"
JOB_SCHEMA = "experiment68-policy-search-job-v1"
RECOMPILE_SCHEMA = "experiment68-proof-recompilation-v1"

# The Exp62 fix1 results archive: frame, qualification receipts, targets and the
# archived policy receipts the 64 shared roots are compared with.
EXP62 = {
    "results_name": "experiment62_multistep_solvable_search_fix1_results.zip",
    "results_sha256": "b2960650f01811d333f0ed4beea422c00d9149eb1f5eac7c55f1333a75230f57",
    "prefix": "artifacts/v62/multistep_solvable_search_fix1/",
    "protocol_version": "experiment62-witness-injected-multistep-search-fix1-v1",
}

REPO_URL = "https://github.com/leanprover-community/mathlib4"
REPO_COMMIT = "29dcec074de168ac2bf835a77ef68bbe069194c5"
TOOLCHAIN = "leanprover/lean4:v4.10.0-rc1"
LEAN_DOJO_VERSION = "4.20.0"
BENCHMARK_RELATIVE = Path("leandojo_benchmark_4/random/test.json")
BENCHMARK_SHA256 = "9f84ac4cbd5ea9031ab335d172e7a5b1873e4ac773721e60cb1a4cc5b4e2a0ae"
# The traced mathlib4 checkout of LeanDojo; Exp62 used the same directory.
DEFAULT_MATHLIB_REPO = Path.home() / (
    ".cache/lean_dojo/leanprover-community-mathlib4-" + REPO_COMMIT + "/mathlib4")
MATHLIB_REPO = Path(os.environ.get("EXP68_MATHLIB_REPO", DEFAULT_MATHLIB_REPO)).expanduser()

POLICIES = ("full", "effect_aware", "global_merge", "random_representative", "head_dedup",
            "fixed_budget_random")
EXP62_POLICIES = ("full", "effect_aware", "head_dedup", "fixed_budget_random")
PRUNING_POLICIES = ("effect_aware", "global_merge")
STRATA = ("authored_depth_2", "authored_depth_3_to_6")
SETS = ("exp62_confirmation", "exp62_unused_qualified")
EXPECTED_ROOTS = {"exp62_confirmation": {"authored_depth_2": 32, "authored_depth_3_to_6": 32},
                  "exp62_unused_qualified": {"authored_depth_2": 6, "authored_depth_3_to_6": 23}}
PILOT_ROOTS_PER_STRATUM = 2  # the first Exp62 pilot roots of each stratum, never in the sample

# Search settings of Exp62, unchanged.
MIN_WITNESS_DEPTH = 2
WITNESS_INSERT_INDEX = 3  # the registered next step is rank four when recognized
MAX_TACTIC_TEXT_BYTES = 2_000
TACTIC_TIMEOUT_SECONDS = 30
QUALIFICATION_TIMEOUT_SECONDS = 1_800
POLICY_TIMEOUT_SECONDS = 240
DOJO_INITIALIZATION_TIMEOUT_SECONDS = 1_800
WORKER_FINALIZATION_GRACE_SECONDS = 120
POLICY_WORKER_OUTER_TIMEOUT_SECONDS = (
    DOJO_INITIALIZATION_TIMEOUT_SECONDS + POLICY_TIMEOUT_SECONDS + WORKER_FINALIZATION_GRACE_SECONDS)
MAX_SEARCH_DEPTH = 6
MAX_EXPANDED_NODES = 32
MAX_TACTIC_INVOCATIONS = 768
RECOMPILE_TIMEOUT_SECONDS = 1_800

# fixed_budget_random keeps the Exp62 seed so that the four Exp62 policies are
# executed exactly as in Exp62. The policy order (six policies) and the random
# representative get new seeds.
RANDOM_POLICY_SEED = 620054
POLICY_ORDER_SEED = 680053
BOOTSTRAP_SEED = 680055
RANDOM_REPRESENTATIVE_SEED = 680056
BOOTSTRAP_REPLICATES = 20_000
ONE_SIDED_Z = 1.6448536269514722
COVERAGE_NONINFERIORITY_MARGIN = 0.05
# Exp62 required 48 full-policy multi-step solves and 60 complete pairs of 64 roots;
# Exp68 keeps the same fractions of its roots.
INFORMATION_FRACTION = (48, 64)
EFFICIENCY_PAIR_FRACTION = (60, 64)

GENERATED_ID_RE = re.compile(r"(?:(?:\?m\.|_uniq\.|_let_match\.|_match\.)\d+|✝\d*)")
WS_RE = re.compile(r"[ \t]+")

PACKAGE_FILES = (
    "experiment68_protocol.py",
    "experiment68_dojo.py",
    "experiment68_source.py",
    "build_exp68_targets.py",
    "experiment68_qualification_worker.py",
    "requalify_exp68.py",
    "freeze_exp68.py",
    "experiment68_policy_worker.py",
    "run_exp68.py",
    "recompile_exp68.py",
    "analyze_exp68.py",
    "audit_exp68.py",
    "export_exp68.py",
    "run_exp68_server_safe.sh",
    "tests/test_exp68_static.py",
    "tests/fake_pipeline/harness.py",
    "tests/fake_pipeline/lib/fakesem.py",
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


def exclusive_json_dump(value: Any, path: str | Path) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("x", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")


def read_json(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def normalize_goal_text(text: Any) -> str:
    """The text48_v1 endpoint key text of Exp62."""
    value = str(text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    value = GENERATED_ID_RE.sub("<GEN>", value)
    return "\n".join(WS_RE.sub(" ", line.strip()) for line in value.splitlines() if line.strip())


def endpoint_key(text: Any) -> str:
    return json_sha256({"canonicalizer": "text48_v1", "state": normalize_goal_text(text)})


def tactic_head(tactic: str) -> str:
    token = re.split(r"[\s\[({|;]+", tactic.strip(), maxsplit=1)[0]
    return token or "<empty>"


def ordered_candidates(panel: Sequence[str], next_witness_tactic: str | None) -> list[str]:
    ordered = list(panel)
    if next_witness_tactic is None or next_witness_tactic not in ordered:
        return ordered
    ordered.remove(next_witness_tactic)
    ordered.insert(min(WITNESS_INSERT_INDEX, len(ordered)), next_witness_tactic)
    return ordered


def policy_order(target_id: str) -> list[str]:
    """A target-specific cyclic order of the six policies, as Exp62 did for four."""
    offset = int(selection_key(POLICY_ORDER_SEED, target_id)[:16], 16) % len(POLICIES)
    return [POLICIES[(offset + i) % len(POLICIES)] for i in range(len(POLICIES))]


def key_groups(children: Sequence[Mapping[str, Any]]) -> list[list[Mapping[str, Any]]]:
    """Children grouped by endpoint key, groups in the order of their first member."""
    groups: dict[str, list[Mapping[str, Any]]] = {}
    for row in children:
        groups.setdefault(str(row["endpoint_key"]), []).append(row)
    return list(groups.values())


def representative(group: Sequence[Mapping[str, Any]], target_id: str, node_identity: str) -> Mapping[str, Any]:
    """The random representative of one key group: a fixed function of root, node, key and child."""
    return min(group, key=lambda row: selection_key(
        RANDOM_REPRESENTATIVE_SEED, target_id, node_identity, row["endpoint_key"], row["child_index"], row["tactic"]))


def choose_children(policy: str, children: Sequence[Mapping[str, Any]], target_id: str, node_identity: str,
                    global_seen: set[str] | None = None) -> list[Mapping[str, Any]]:
    rows = list(children)
    if policy == "full":
        return rows
    if policy == "random_representative":
        # The representative takes the place of the first member of its group, so the
        # queue order is that of effect_aware and only the kept member can differ.
        return [representative(group, target_id, node_identity) for group in key_groups(rows)]
    if policy == "global_merge":
        if global_seen is None:
            raise ValueError("global_merge needs the set of keys already kept in the search")
        selected, seen = [], set(global_seen)
        for row in rows:
            key = str(row["endpoint_key"])
            if key not in seen:
                seen.add(key)
                selected.append(row)
        return selected
    if policy == "fixed_budget_random":
        effect_count = len(choose_children("effect_aware", rows, target_id, node_identity))
        ranked = sorted(enumerate(rows), key=lambda pair: selection_key(
            RANDOM_POLICY_SEED, target_id, node_identity, pair[0], pair[1]["tactic"]))
        keep = {index for index, _ in ranked[:effect_count]}
        return [row for index, row in enumerate(rows) if index in keep]
    if policy == "effect_aware":
        key = lambda row: row["endpoint_key"]  # noqa: E731
    elif policy == "head_dedup":
        key = lambda row: row["head"]  # noqa: E731
    else:
        raise ValueError(f"unknown policy: {policy}")
    seen_keys: set[str] = set()
    selected: list[Mapping[str, Any]] = []
    for row in rows:
        identity = str(key(row))
        if identity not in seen_keys:
            seen_keys.add(identity)
            selected.append(row)
    return selected


def control_unit_id(target_id: str) -> str:
    """The recompilation unit of a root's authored witness."""
    return json_sha256(["control", target_id])[:24]


def proof_unit_id(target_id: str, proof: Sequence[str]) -> str:
    """The recompilation unit of a found proof; policies that found the same proof share it."""
    return json_sha256(["proof", target_id, list(proof)])[:24]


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
            raise ValueError(f"Exp68 implementation changed after freezing: {path}")


def find_archive(name: str, explicit: str | None = None) -> Path:
    candidates = [Path(explicit)] if explicit else [MZX_ROOT / "exports" / name, MZX_ROOT / name]
    for path in candidates:
        if path.is_file():
            return path.resolve()
    raise FileNotFoundError(f"{name} not found; tried {candidates}")
