"""Constants and frozen rules of Experiment 71: the fixed-list search of Exp70, with three corrections.

Exp70 pruned duplicate children in real LeanDojo search with three keys (text,
structure, both). Its review found three ways in which the search did not match
the model of the manuscript, and a weakness of the test itself.

- The generic tactics held three near copies (ring_nf next to ring, the Aesop
  configuration with maxRuleApplications := 16 next to the one with 32, and
  ``constructor <;> try assumption`` next to ``constructor``). Most of the
  saving came from them.
- The next authored step was recognized by the text key of the node, so a node
  with the same text and another structure also received it.
- A child whose text key equalled that of an ancestor was rejected in every
  policy, so even full expansion merged states by text.
- Few of the children discarded by text differed in structure, so a search
  could hardly lose a proof through them.

Exp71 repeats the search on the same roots (the 4 pilot and the 93 formal roots
of Exp68 and Exp70), in the same environment and with the same REPL as Exp70
(its build is used as it is, checked against its receipt), and changes exactly
this.

- The three near copies are removed from the generic tactics of every root,
  unless the tactic is an authored step of that root.
- The authored proof of every root is replayed once (requalify_exp71.py), and
  the next authored step is recognized by the both key of the node.
- A child whose both key equals that of an ancestor is rejected, in every
  policy.
- A seventh policy, sibling_text_divergent, keeps of each text group of
  siblings a member whose structure differs from the first member's when there
  is one. If the text key is safe, this choice cannot change what is proved
  (Corollary 1); if it is not, this is where it shows.
- After a tactic exceeds its time limit, LeanDojo does not resynchronize, so the
  worker closes the session, opens a new one and replays the path of the node
  before it runs another tactic. Exp62, Exp68 and Exp70 went on in the same
  session.

Seven policies run at every root.

- full                    every child is kept;
- sibling_text            the first child of each text key among the children of one node;
- sibling_text_divergent  of each text group of siblings, the first member whose structure
                          differs from the first member's, or the first member if there is none;
- sibling_both            the first child of each both key among siblings;
- sibling_struct          the first child of each structure key among siblings;
- global_text             a child is kept only the first time its text key is kept anywhere;
- global_both             the same with the both key.

The decision is made for sibling_both and global_both, with the four conditions
of Exp62, Exp68 and Exp70. The other policies are descriptive.

This module imports nothing from earlier packages; the shared primitives are
copied here and checked by the static tests against values computed with the
Exp68 and Exp70 code.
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
ARTIFACT_ROOT = Path(os.environ.get("EXP71_ROOT", MZX_ROOT / "artifacts/v71/fixed_list_search")).resolve()
# The REPL built for Exp70 is used unchanged.
REPL_ROOT = Path(os.environ.get("EXP71_REPL_ROOT", MZX_ROOT / "artifacts/v70/structure_key_search/repl")).resolve()

VERSION = 1
PROTOCOL_VERSION = "experiment71-fixed-list-search-v1"
JOB_SCHEMA = "experiment71-policy-search-job-v1"
REQUALIFY_SCHEMA = "experiment71-requalification-v1"
RECOMPILE_SCHEMA = "experiment71-proof-recompilation-v1"
STRUCTURE_KEY_PREFIX = "exp70-structure-v1:"
# The both key of Exp70, so that keys of the two experiments can be compared.
BOTH_CANONICALIZER = "exp70_both_v1"

# The Exp68 results archive: the frozen roots, their panels and authored proofs.
EXP68 = {
    "results_name": "experiment68_search_policies_results.zip",
    "results_sha256": "5377c290ebe174ccea0738776c179e0a2b34c54e66f9583a8b0fc5f34fbc0f98",
    "prefix": "artifacts/v68/search_policies/",
    "protocol_version": "experiment68-search-policies-v1",
}
# The frozen target files of Exp68, which Exp70 copied byte for byte.
EXP68_TARGETS_SHA256 = {
    "pilot": "76239f52a8d6d22581ee3cc658d03fa6a0f3b58aa267949be68f04aecf1fae2b",
    "formal": "fbdb9494c8bb2a6f4a2ce556b1033577ee1904223b0593eac313361e9f3c57e1",
}
# The receipt of the Exp70 REPL build (repl/receipt.json in the Exp70 results archive) and its files.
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
MATHLIB_REPO = Path(os.environ.get("EXP71_MATHLIB_REPO", DEFAULT_MATHLIB_REPO)).expanduser()

# The near copies removed from the generic tactics (manuscript Section 6.4, Online Resource 1 S12.5).
REMOVED_GENERIC_TACTICS = ("ring_nf", "aesop (config := { maxRuleApplications := 16 })",
                           "constructor <;> try assumption")
EXP68_GENERIC_TACTICS = 24

KEYS = ("text", "struct", "both")
POLICIES = ("full", "sibling_text", "sibling_text_divergent", "sibling_both", "sibling_struct", "global_text",
            "global_both")
POLICY_KEY = {"sibling_text": "text", "sibling_text_divergent": "text", "sibling_both": "both",
              "sibling_struct": "struct", "global_text": "text", "global_both": "both"}
SIBLING_POLICIES = ("sibling_text", "sibling_text_divergent", "sibling_both", "sibling_struct")
GLOBAL_POLICIES = ("global_text", "global_both")
PRUNING_POLICIES = SIBLING_POLICIES + GLOBAL_POLICIES
PRIMARY_POLICIES = ("sibling_both", "global_both")
# Pairs compared root by root.
KEY_COMPARISONS = (("sibling_both", "sibling_text"), ("global_both", "global_text"),
                   ("sibling_text_divergent", "sibling_text"))
# The key by which the next authored step is recognized and by which a child is compared with its ancestors.
WITNESS_KEY = "both"
ANCESTOR_KEY = "both"

STRATA = ("authored_depth_2", "authored_depth_3_to_6")
SETS = ("exp62_confirmation", "exp62_unused_qualified")
EXPECTED_ROOTS = {"pilot": 4, "formal": 93}

# Search settings of Exp62, Exp68 and Exp70, unchanged.
MIN_WITNESS_DEPTH = 2
WITNESS_INSERT_INDEX = 3  # the registered next step is rank four when recognized
TACTIC_TIMEOUT_SECONDS = 30
POLICY_TIMEOUT_SECONDS = 240
DOJO_INITIALIZATION_TIMEOUT_SECONDS = 1_800
MAX_SEARCH_DEPTH = 6
MAX_EXPANDED_NODES = 32
MAX_TACTIC_INVOCATIONS = 768
# New in Exp71: a fresh session after a tactic timeout. The time spent reopening and replaying is
# not charged to the policy clock and the replayed tactics are not charged to the call budget.
MAX_SESSION_RESTARTS = 12
WORKER_FINALIZATION_GRACE_SECONDS = 120
POLICY_WORKER_OUTER_TIMEOUT_SECONDS = (
    (1 + MAX_SESSION_RESTARTS) * DOJO_INITIALIZATION_TIMEOUT_SECONDS + 2 * POLICY_TIMEOUT_SECONDS
    + WORKER_FINALIZATION_GRACE_SECONDS)
REQUALIFY_OUTER_TIMEOUT_SECONDS = DOJO_INITIALIZATION_TIMEOUT_SECONDS + 600
RECOMPILE_TIMEOUT_SECONDS = 1_800

POLICY_ORDER_SEED = 710053
BOOTSTRAP_SEED = 710055
BOOTSTRAP_REPLICATES = 20_000
ONE_SIDED_Z = 1.6448536269514722
COVERAGE_NONINFERIORITY_MARGIN = 0.05
INFORMATION_FRACTION = (48, 64)
EFFICIENCY_PAIR_FRACTION = (60, 64)

GENERATED_ID_RE = re.compile(r"(?:(?:\?m\.|_uniq\.|_let_match\.|_match\.)\d+|✝\d*)")
WS_RE = re.compile(r"[ \t]+")

PACKAGE_FILES = (
    "experiment71_protocol.py",
    "experiment71_dojo.py",
    "experiment71_source.py",
    "build_exp71_frame.py",
    "experiment71_requalify_worker.py",
    "requalify_exp71.py",
    "freeze_exp71.py",
    "experiment71_policy_worker.py",
    "run_exp71.py",
    "recompile_exp71.py",
    "analyze_exp71.py",
    "audit_exp71.py",
    "export_exp71.py",
    "run_exp71_server_safe.sh",
    "tests/test_exp71_static.py",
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
    """The text48_v1 endpoint key text of Exp62, Exp68 and Exp70."""
    value = str(text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    value = GENERATED_ID_RE.sub("<GEN>", value)
    return "\n".join(WS_RE.sub(" ", line.strip()) for line in value.splitlines() if line.strip())


def text_key(text: Any) -> str:
    """The endpoint key of Exp62, Exp68 and Exp70, byte for byte."""
    return json_sha256({"canonicalizer": "text48_v1", "state": normalize_goal_text(text)})


def both_key(text: str, struct: str) -> str:
    return json_sha256({"canonicalizer": BOTH_CANONICALIZER, "text": text, "struct": struct})


def child_keys(text: str, struct: str) -> dict[str, str]:
    return {"text": text, "struct": struct, "both": both_key(text, struct)}


def tactic_head(tactic: str) -> str:
    token = re.split(r"[\s\[({|;]+", tactic.strip(), maxsplit=1)[0]
    return token or "<empty>"


def reduced_panel(panel: Sequence[str], authored: Sequence[str]) -> list[str]:
    """The Exp68 panel without the three near copies, except those that are authored steps; order kept."""
    keep = set(authored)
    return [t for t in panel if t not in REMOVED_GENERIC_TACTICS or t in keep]


def ordered_candidates(panel: Sequence[str], next_witness_tactic: str | None) -> list[str]:
    ordered = list(panel)
    if next_witness_tactic is None or next_witness_tactic not in ordered:
        return ordered
    ordered.remove(next_witness_tactic)
    ordered.insert(min(WITNESS_INSERT_INDEX, len(ordered)), next_witness_tactic)
    return ordered


def policy_order(target_id: str) -> list[str]:
    """A target-specific cyclic order of the seven policies."""
    offset = int(selection_key(POLICY_ORDER_SEED, target_id)[:16], 16) % len(POLICIES)
    return [POLICIES[(offset + i) % len(POLICIES)] for i in range(len(POLICIES))]


def key_groups(children: Sequence[Mapping[str, Any]], kind: str) -> list[list[Mapping[str, Any]]]:
    """Children grouped by one key, groups in the order of their first member."""
    groups: dict[str, list[Mapping[str, Any]]] = {}
    for row in children:
        groups.setdefault(str(row["keys"][kind]), []).append(row)
    return list(groups.values())


def divergent_member(group: Sequence[Mapping[str, Any]]) -> Mapping[str, Any]:
    """The first member whose structure differs from the first member's, or the first member."""
    first = group[0]
    return next((row for row in group[1:] if row["keys"]["struct"] != first["keys"]["struct"]), first)


def choose_children(policy: str, children: Sequence[Mapping[str, Any]],
                    global_seen: set[str] | None = None) -> list[Mapping[str, Any]]:
    """The children a policy keeps, in the order they were produced.

    A sibling policy keeps one child of each key among the children of one node:
    the first one, or for sibling_text_divergent the member that divergent_member
    names. A global policy keeps a child only if its key is not in ``global_seen``
    (the keys already kept anywhere in the search) and was not kept earlier among
    these children.
    """
    rows = list(children)
    if policy == "full":
        return rows
    if policy not in POLICY_KEY:
        raise ValueError(f"unknown policy: {policy}")
    kind = POLICY_KEY[policy]
    if policy == "sibling_text_divergent":
        chosen = {id(divergent_member(group)) for group in key_groups(rows, kind)}
        return [row for row in rows if id(row) in chosen]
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
    return json_sha256(["control", target_id])[:24]


def proof_unit_id(target_id: str, proof: Sequence[str]) -> str:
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
            raise ValueError(f"Exp71 implementation changed after freezing: {path}")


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
