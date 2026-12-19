"""Build and freeze the Exp66 sampling pool from the enumeration.

A step enters the pool when all of the following hold.

* Theorem rules (those of the Exp51 enumeration). The step belongs to a
  declaration that is a theorem, whose value is a `by` block, whose source
  text has no `sorry` or `admit`, whose final proof term has no `sorry`, and
  whose name was not already seen in an earlier file of the same repository.
* Step rules. The step is a tactic (not the `;` token between two tactics nor
  a wrapper node), is an element of a tactic sequence (not a rewrite rule
  inside `rw [...]`), is not a bullet and contains no bullet, was executed
  exactly once (its source span occurs once in the information tree), starts
  from exactly one goal, and is not the first step of the theorem.

The step number of a step is its rank, by start position, among the distinct
start positions of the theorem's tactic-sequence elements, bullets, tokens and
wrapper nodes not counted. Strata are step 2, steps 3 to 5, and step 6 or later. Within a
repository and stratum the pool is ordered by the SHA-256 of the seed, the
repository, the file, the theorem and the span. The pool is written before any
step is replayed.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from experiment66_protocol import (
    ARTIFACT_ROOT, BULLET_KIND, FRAMES, INCOMPLETE_PROOF_RE, PROTOCOL_VERSION, QUOTAS, SAMPLE_SEED,
    SEQUENCE_KINDS, STRATA, STRATUM_FILL_ORDER, assert_sealed, atomic_json_dump, atomic_jsonl_dump,
    file_sha256, json_sha256, read_json, safe_slug, seal, selection_key, stratum_of,
)
from enumerate_exp66 import output_path

POOL_RULES = __doc__


def is_tactic(node: dict[str, Any]) -> bool:
    return node["atom"] is False and node["kind"] != "null"


def step_numbers(nodes: list[dict[str, Any]]) -> dict[int, int]:
    """Start position -> step number for the nodes of one theorem."""
    starts = sorted({n["start"] for n in nodes
                     if n["parentKind"] in SEQUENCE_KINDS and n["kind"] != BULLET_KIND and is_tactic(n)})
    return {start: index + 1 for index, start in enumerate(starts)}


def normalized_source(data: bytes) -> bytes:
    """Lean reads a source file with CRLF line endings normalized to LF."""
    return data.replace(b"\r\n", b"\n")


def pool_from_file(slug: str, frame: str, commit: str, relative: str, source_sha: str,
                   source: bytes, value: dict[str, Any], seen: set[str],
                   counts: Counter) -> list[dict[str, Any]]:
    """Pool entries of one enumerated file. `seen` holds theorem names of earlier files."""
    text = normalized_source(source)
    commands = {c["index"]: c for c in value.get("commands", [])}
    by_decl: dict[tuple[int, str], list[dict[str, Any]]] = defaultdict(list)
    for node in value.get("nodes", []):
        if node.get("parentDecl") is None:
            counts["node_outside_declaration"] += 1
            continue
        by_decl[(node["commandIndex"], node["parentDecl"])].append(node)
    entries = []
    file_names: set[str] = set()
    for (command_index, decl), nodes in sorted(by_decl.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        command = commands[command_index]
        record = next((d for d in command["decls"] if d["name"] == decl), {"kind": "missing"})
        if record["kind"] != "theorem":
            counts["declaration_not_theorem"] += 1
            continue
        counts["theorems_seen"] += 1
        if decl in seen:
            counts["theorem_duplicate_name"] += 1
            continue
        file_names.add(decl)
        if not command.get("tacticProof"):
            counts["theorem_not_tactic_proof"] += 1
            continue
        start, stop = command.get("start"), command.get("stop")
        command_text = text[start:stop].decode("utf-8", "replace") if start is not None and stop is not None else ""
        if record.get("valueHasSorry") is not False or INCOMPLETE_PROOF_RE.search(command_text):
            counts["theorem_incomplete_proof"] += 1
            continue
        counts["theorems_eligible"] += 1
        numbers = step_numbers(nodes)
        theorem_key = json_sha256([slug, relative, decl])
        for node in nodes:
            if not is_tactic(node):
                counts["step_not_a_tactic"] += 1
                continue
            if node["parentKind"] not in SEQUENCE_KINDS:
                counts["step_rewrite_rule"] += 1
                continue
            if node["kind"] == BULLET_KIND or "·" in node["text"]:
                counts["step_bullet"] += 1
                continue
            if node["spanCount"] != 1:
                counts["step_repeated_span"] += 1
                continue
            if node["goalsBefore"] != 1 or node.get("beforeText") is None:
                counts["step_not_one_goal"] += 1
                continue
            step = numbers.get(node["start"], 0)
            if node["theoremStart"] or step <= 1:
                counts["step_theorem_start"] += 1
                continue
            stratum = stratum_of(step)
            counts[f"pool_{stratum}"] += 1
            identity = {"slug": slug, "commit": commit, "file_path": relative, "decl_name": decl,
                        "target_pos": node["start"], "target_end_pos": node["stop"]}
            theorem_id = json_sha256(identity)
            entries.append({
                **identity, "frame": frame, "theorem_id": theorem_id, "rid": theorem_id[:20],
                "theorem_key": theorem_key, "source_file_sha256": source_sha,
                "command_index": command_index, "step": step, "stratum": stratum,
                "selection_key": selection_key(slug, relative, decl, node["start"], node["stop"]),
                "authored_tactic": node["text"], "tactic_kind": node["kind"],
                "enumerated_root_state": node["beforeText"], "goals_after": node["goalsAfter"],
                "position": {k: node[k] for k in ("firstInSequence", "goalIsBlockStart",
                                                  "blockIsFirstInCommand", "theoremStart")},
            })
    seen |= file_names
    return entries


def build(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    target = root / "pool/receipt.json"
    if target.exists():
        raise FileExistsError(f"pool already frozen: {target}")
    enumeration = read_json(root / "enumeration/receipt.json")
    assert_sealed(enumeration, "enumeration receipt")
    if enumeration.get("partial"):
        raise ValueError("the enumeration was partial (--only); enumerate all repositories first")
    mapping = read_json(root / "environment/checkout_map.json")["repositories"]
    repositories = read_json(root / "frame/repositories.json")
    pool: list[dict[str, Any]] = []
    per_repo = []
    for repo in sorted(repositories, key=lambda r: (FRAMES.index(r["frame"]), r["slug"])):
        slug, frame = repo["slug"], repo["frame"]
        counts: Counter = Counter()
        entries: list[dict[str, Any]] = []
        if slug in mapping:
            project = Path(mapping[slug])
            inventory = read_json(root / "enumeration/inventories" / f"{safe_slug(slug)}.json")
            seen: set[str] = set()
            for item in inventory:
                counts[f"file_{item['status']}"] += 1
                if item["status"] != "enumerate":
                    continue
                out = output_path(root, slug, item["path"])
                receipt_path = out.with_name(out.name + ".receipt.json")
                receipt = read_json(receipt_path) if receipt_path.is_file() else {}
                if not (receipt.get("ok") and receipt.get("header_ok")) or not out.is_file():
                    counts["file_enumeration_failed"] += 1
                    continue
                if file_sha256(out) != receipt.get("output_sha256"):
                    raise ValueError(f"enumeration output changed: {out}")
                data = (project / item["path"]).read_bytes()
                if file_sha256(project / item["path"]) != item["sha256"]:
                    raise ValueError(f"source changed after enumeration: {slug} {item['path']}")
                entries += pool_from_file(slug, frame, repo["commit"], item["path"], item["sha256"],
                                          data, read_json(out), seen, counts)
        entries.sort(key=lambda e: (STRATA.index(e["stratum"]), e["selection_key"]))
        availability = {s: {"steps": sum(e["stratum"] == s for e in entries),
                            "theorems": len({e["theorem_key"] for e in entries if e["stratum"] == s})}
                        for s in STRATA}
        per_repo.append({"slug": slug, "frame": frame, "checkout_verified": slug in mapping,
                         "counts": dict(sorted(counts.items())), "availability": availability,
                         "quotas": QUOTAS[frame]})
        pool += entries
    atomic_jsonl_dump(pool, root / "pool/pool.jsonl")
    value = seal({
        "version": 1, "protocol_version": PROTOCOL_VERSION,
        "rules": POOL_RULES, "sample_seed": SAMPLE_SEED, "quotas": QUOTAS,
        "stratum_fill_order": list(STRATUM_FILL_ORDER),
        "enumeration_receipt_sha256": file_sha256(root / "enumeration/receipt.json"),
        "repositories": per_repo, "pool_steps": len(pool),
        "pool_sha256": file_sha256(root / "pool/pool.jsonl"),
        "scientific_candidate_tactics_executed": 0,
    })
    atomic_json_dump(value, target)
    print(json.dumps({"pool_steps": len(pool), "pool_sha256": value["pool_sha256"]}, indent=2))
    for r in per_repo:
        a = r["availability"]
        print(f"EXP66-POOL {r['slug']} " + " ".join(f"{s}={a[s]['theorems']}/{r['quotas'][s]}" for s in STRATA))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    return parser.parse_args()


if __name__ == "__main__":
    build(parse_args())
