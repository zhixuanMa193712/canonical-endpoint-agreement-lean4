"""Constants and frozen rules of Experiment 70: duplicate pruning with a structure key in real LeanDojo search.

Exp68 pruned duplicate children by the printed text of the state, because
LeanDojo returns only that text. Exp69 then showed that states with the same
text can behave differently, and that states equal in text and in structure
did not. Exp70 repeats the search of Exp68 on the same 93 theorems, in the same
environment (mathlib4 commit 29dcec07, Lean v4.10.0-rc1, LeanDojo 4.20.0), with
a REPL that also returns a structure key (lean/Exp70Structure.lean), and
compares three keys for pruning:

- text    the text key of Exp62 and Exp68 (text48_v1), unchanged;
- struct  the structure key, which ignores hypothesis names and case tags;
- both    equal text and equal structure.

Six policies run at every root.

- full            every child is kept (Exp68 ``full``);
- sibling_text    among the children of one node, the first of each text key
                  is kept (Exp68 ``effect_aware``);
- sibling_both    the same with the both key;
- sibling_struct  the same with the structure key;
- global_text     a child is kept only the first time its text key is kept
                  anywhere in the search (Exp68 ``global_merge``);
- global_both     the same with the both key.

Everything else is the search of Exp62 and Exp68, in every policy: breadth
first, the candidate panel of the root with the registered next authored step
at rank four (recognized by the text key of the node), a child whose text key
equals that of an ancestor is rejected, and the budgets. The policies differ
only in which children are discarded as duplicates.

This module imports nothing from the Exp68 package; the shared primitives are
copied here and checked against values computed with the Exp68 code by the
static tests.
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
ARTIFACT_ROOT = Path(os.environ.get("EXP70_ROOT", MZX_ROOT / "artifacts/v70/structure_key_search")).resolve()

VERSION = 1
PROTOCOL_VERSION = "experiment70-structure-key-search-v1"
JOB_SCHEMA = "experiment70-policy-search-job-v1"
RECOMPILE_SCHEMA = "experiment70-proof-recompilation-v1"
REPL_SCHEMA = "experiment70-repl-build-v1"
STRUCTURE_KEY_PREFIX = "exp70-structure-v1:"

# The Exp68 results archive: the frozen roots (pilot and formal) and the receipts
# that the three text policies are compared with.
EXP68 = {
    "results_name": "experiment68_search_policies_results.zip",
    "results_sha256": "5377c290ebe174ccea0738776c179e0a2b34c54e66f9583a8b0fc5f34fbc0f98",
    "prefix": "artifacts/v68/search_policies/",
    "protocol_version": "experiment68-search-policies-v1",
}

REPO_URL = "https://github.com/leanprover-community/mathlib4"
REPO_COMMIT = "29dcec074de168ac2bf835a77ef68bbe069194c5"
TOOLCHAIN = "leanprover/lean4:v4.10.0-rc1"
LEAN_VERSION_MARK = "4.10.0-rc1"
LEAN_DOJO_VERSION = "4.20.0"
# The traced mathlib4 checkout of LeanDojo; Exp62 and Exp68 used the same directory.
DEFAULT_MATHLIB_REPO = Path.home() / (
    ".cache/lean_dojo/leanprover-community-mathlib4-" + REPO_COMMIT + "/mathlib4")
MATHLIB_REPO = Path(os.environ.get("EXP70_MATHLIB_REPO", DEFAULT_MATHLIB_REPO)).expanduser()

KEYS = ("text", "struct", "both")
POLICIES = ("full", "sibling_text", "sibling_both", "sibling_struct", "global_text", "global_both")
POLICY_KEY = {"sibling_text": "text", "sibling_both": "both", "sibling_struct": "struct",
              "global_text": "text", "global_both": "both"}
SIBLING_POLICIES = ("sibling_text", "sibling_both", "sibling_struct")
GLOBAL_POLICIES = ("global_text", "global_both")
PRUNING_POLICIES = SIBLING_POLICIES + GLOBAL_POLICIES
# The two policies the decision is made for; the others are descriptive.
PRIMARY_POLICIES = ("sibling_both", "global_both")
# The Exp68 policy that an Exp70 policy repeats exactly.
EXP68_POLICY = {"full": "full", "sibling_text": "effect_aware", "global_text": "global_merge"}
# Pairs compared root by root: the both key against the text key.
KEY_COMPARISONS = (("sibling_both", "sibling_text"), ("global_both", "global_text"))

STRATA = ("authored_depth_2", "authored_depth_3_to_6")
SETS = ("exp62_confirmation", "exp62_unused_qualified")
EXPECTED_ROOTS = {"pilot": 4, "formal": 93}

# Search settings of Exp62 and Exp68, unchanged.
MIN_WITNESS_DEPTH = 2
WITNESS_INSERT_INDEX = 3  # the registered next step is rank four when recognized
TACTIC_TIMEOUT_SECONDS = 30
POLICY_TIMEOUT_SECONDS = 240
DOJO_INITIALIZATION_TIMEOUT_SECONDS = 1_800
WORKER_FINALIZATION_GRACE_SECONDS = 120
POLICY_WORKER_OUTER_TIMEOUT_SECONDS = (
    DOJO_INITIALIZATION_TIMEOUT_SECONDS + POLICY_TIMEOUT_SECONDS + WORKER_FINALIZATION_GRACE_SECONDS)
MAX_SEARCH_DEPTH = 6
MAX_EXPANDED_NODES = 32
MAX_TACTIC_INVOCATIONS = 768
RECOMPILE_TIMEOUT_SECONDS = 1_800
REPL_BUILD_TIMEOUT_SECONDS = 1_800

POLICY_ORDER_SEED = 700053
BOOTSTRAP_SEED = 700055
BOOTSTRAP_REPLICATES = 20_000
ONE_SIDED_Z = 1.6448536269514722
COVERAGE_NONINFERIORITY_MARGIN = 0.05
# The fractions of Exp62 and Exp68.
INFORMATION_FRACTION = (48, 64)
EFFICIENCY_PAIR_FRACTION = (60, 64)

GENERATED_ID_RE = re.compile(r"(?:(?:\?m\.|_uniq\.|_let_match\.|_match\.)\d+|✝\d*)")
WS_RE = re.compile(r"[ \t]+")

PACKAGE_FILES = (
    "experiment70_protocol.py",
    "experiment70_repl_patch.py",
    "build_exp70_repl.py",
    "experiment70_dojo.py",
    "experiment70_source.py",
    "build_exp70_frame.py",
    "freeze_exp70.py",
    "experiment70_policy_worker.py",
    "run_exp70.py",
    "recompile_exp70.py",
    "analyze_exp70.py",
    "audit_exp70.py",
    "export_exp70.py",
    "run_exp70_server_safe.sh",
    "lean/Exp70Structure.lean",
    "tests/StructureCases.lean",
    "tests/ReplToy.lean.template",
    "tests/repl_requests.jsonl",
    "tests/ReplLimits.lean.template",
    "tests/repl_limit_requests.jsonl",
    "tests/test_exp70_static.py",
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


def read_json(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def normalize_goal_text(text: Any) -> str:
    """The text48_v1 endpoint key text of Exp62 and Exp68."""
    value = str(text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    value = GENERATED_ID_RE.sub("<GEN>", value)
    return "\n".join(WS_RE.sub(" ", line.strip()) for line in value.splitlines() if line.strip())


def text_key(text: Any) -> str:
    """The endpoint key of Exp62 and Exp68, byte for byte."""
    return json_sha256({"canonicalizer": "text48_v1", "state": normalize_goal_text(text)})


def both_key(text: str, struct: str) -> str:
    return json_sha256({"canonicalizer": "exp70_both_v1", "text": text, "struct": struct})


def child_keys(text: str, struct: str) -> dict[str, str]:
    return {"text": text, "struct": struct, "both": both_key(text, struct)}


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
    """A target-specific cyclic order of the six policies, as Exp62 and Exp68 did."""
    offset = int(selection_key(POLICY_ORDER_SEED, target_id)[:16], 16) % len(POLICIES)
    return [POLICIES[(offset + i) % len(POLICIES)] for i in range(len(POLICIES))]


def key_groups(children: Sequence[Mapping[str, Any]], kind: str) -> list[list[Mapping[str, Any]]]:
    """Children grouped by one key, groups in the order of their first member."""
    groups: dict[str, list[Mapping[str, Any]]] = {}
    for row in children:
        groups.setdefault(str(row["keys"][kind]), []).append(row)
    return list(groups.values())


def choose_children(policy: str, children: Sequence[Mapping[str, Any]],
                    global_seen: set[str] | None = None) -> list[Mapping[str, Any]]:
    """The children a policy keeps, in the order they were produced.

    A sibling policy keeps the first child of each key among the children of one
    node. A global policy keeps a child only if its key is not in ``global_seen``
    (the keys already kept anywhere in the search) and was not kept earlier among
    these children.
    """
    rows = list(children)
    if policy == "full":
        return rows
    if policy not in POLICY_KEY:
        raise ValueError(f"unknown policy: {policy}")
    kind = POLICY_KEY[policy]
    if policy in GLOBAL_POLICIES:
        if global_seen is None:
            raise ValueError(f"{policy} needs the set of keys already kept in the search")
        seen = set(global_seen)
    else:
        seen = set()
    selected: list[Mapping[str, Any]] = []
    for row in rows:
        identity = str(row["keys"][kind])
        if identity not in seen:
            seen.add(identity)
            selected.append(row)
    return selected


def split_groups(children: Sequence[Mapping[str, Any]], outer: str, inner: str) -> int:
    """How many groups of the ``outer`` key hold children with more than one ``inner`` key."""
    return sum(len({str(row["keys"][inner]) for row in group}) > 1 for group in key_groups(children, outer))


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
            raise ValueError(f"Exp70 implementation changed after freezing: {path}")


def find_archive(name: str, explicit: str | None = None) -> Path:
    candidates = [Path(explicit)] if explicit else [MZX_ROOT / "exports" / name, MZX_ROOT / name]
    for path in candidates:
        if path.is_file():
            return path.resolve()
    raise FileNotFoundError(f"{name} not found; tried {candidates}")


def repl_paths(root: Path) -> dict[str, Path]:
    """Where the Exp70 REPL lives inside the artifact root."""
    base = Path(root) / "repl"
    return {"base": base, "src": base / "src", "lib": base / "lib", "selftest": base / "selftest",
            "receipt": base / "receipt.json"}


def validate_repl(root: Path) -> dict[str, Any]:
    """The sealed REPL build receipt, after checking that the built files are the recorded ones."""
    paths = repl_paths(root)
    receipt = read_json(paths["receipt"])
    assert_sealed(receipt, "Exp70 REPL receipt")
    if receipt.get("selftests_passed") is not True:
        raise ValueError("the Exp70 REPL did not pass its self-tests")
    for row in receipt["files"]:
        path = paths["base"] / row["path"]
        if not path.is_file() or file_sha256(path) != row["sha256"]:
            raise ValueError(f"the Exp70 REPL changed after it was built: {path}")
    return receipt
