"""Build the Exp69 frame from the exported results of Exp65 (fix1), Exp66 (fix1) and Exp67.

Formal roots are the Exp67 formal roots (the Exp65 roots and the Exp66 frame roots) whose
23-program row is strictly evaluable. Their branches are the 23 programs (from the Exp65 or
Exp66 fix1 row) and the candidates of the two models (from the Exp67 rows of a model whose
chunks are all strictly evaluable, with the same initial state). Pilot roots are the 20 Exp67
pilot roots (Exp66 spare roots, in no sample); their branches are the model candidates of the
Exp67 preflight.

A branch is a member when it succeeds strictly, leaves at least one goal and changes the state
under the textual or the structural key; members with the same tactic text are one member
(first in the order panel, BFS-Prover, ReProver). Two members of a root form a pair when their
endpoints agree under one key or both. Pairs that agree under one key only are all kept; of
the pairs that agree under both, a sample of at most 2,000 is kept, the pairs with the smallest
SHA-256 of (seed, pair id). For each root and key, the members of the kept pairs that agree under
that key form a group; the first member of a group is its anchor, where the model samples the
continuations of the group. Nothing is executed here.
"""
from __future__ import annotations

import argparse
import itertools
import json
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from experiment69_protocol import (
    ARCHIVES, ARTIFACT_ROOT, BOTH_SAMPLE_MAX, CLASS_KEYS, CLASSES, MODELS_67, PREDECESSOR, PROTOCOL_VERSION,
    SAMPLE_SEED, VERSION,
    assert_sealed, atomic_json_dump, atomic_jsonl_dump, candidate_key, file_sha256, find_archive, json_sha256,
    pair_class, root_file, safe_slug, seal, text_sha256,
)

ROOT_FIELDS = ("root_id", "source", "arm", "frame", "slug", "commit", "file_path", "source_file_sha256", "decl_name",
               "theorem_id", "rid", "target_pos", "target_end_pos", "authored_tactic", "source_root_id")


class Archive:
    def __init__(self, source: str, path: Path):
        self.source, self.path, self.prefix = source, path, ARCHIVES[source]["prefix"]
        self.zip = zipfile.ZipFile(path)
        self.names = set(self.zip.namelist())

    def json(self, member: str) -> Any:
        return json.loads(self.zip.read(self.prefix + member).decode("utf-8"))

    def jsonl(self, member: str) -> list[dict[str, Any]]:
        return [json.loads(x) for x in self.zip.read(self.prefix + member).decode("utf-8").splitlines() if x.strip()]

    def has(self, member: str) -> bool:
        return self.prefix + member in self.names

    def state(self, sha: str) -> str:
        text = self.zip.read(self.prefix + f"content_store/endpoint_raw/{sha[:2]}/{sha}.txt").decode("utf-8")
        if text_sha256(text) != sha:
            raise ValueError(f"{self.source}: state hash mismatch {sha}")
        return text


def panel_rows(archive: Archive) -> dict[str, dict[str, Any]]:
    out = {}
    for r in archive.json("frame/roots.json"):
        member = f"execution/rows/{r['frame']}/{safe_slug(r['slug'])}/{r['rid']}.json"
        if archive.has(member):
            row = archive.json(member)
            assert_sealed(row, f"{archive.source} row {r['root_id']}")
            out[f"{archive.source}:{r['root_id']}"] = row
    return out


def model_rows(c: Archive, entry: dict[str, Any], model: str, chunks: int, base: str) -> list[dict[str, Any]] | None:
    rows = []
    for k in range(chunks):
        member = f"{base}/{model}/{entry['file']}.c{k}.json"
        if not c.has(member):
            return None
        row = c.json(member)
        assert_sealed(row, f"Exp67 row {entry['root_id']} {model} {k}")
        if row.get("root_id") != entry["root_id"] or row.get("model") != model or row.get("chunk_index") != k:
            raise ValueError(f"Exp67 row identity changed: {member}")
        rows.append(row)
    return rows


def members_from(branches: list[dict[str, Any]], initial: dict[str, Any], source: str, archive: str) -> list[dict]:
    out = []
    for position, b in enumerate(branches):
        if b.get("strict_success") is not True:
            continue
        end = (b.get("strict") or {}).get("endpoint")
        if not end or int(end["goal_count"]) == 0:
            continue
        changed_text, changed_struct = end["key_text"] != initial["key_text"], end["key_struct"] != initial["key_struct"]
        if not (changed_text or changed_struct):
            continue
        out.append({"source": source, "archive": archive, "tactic": candidate_key(b["tactic"]),
                    "source_position": position, "goal_count": int(end["goal_count"]),
                    "key_text": end["key_text"], "key_struct": end["key_struct"],
                    "raw_state_sha256": end["raw_state_sha256"], "struct_state_sha256": end.get("struct_state_sha256"),
                    "changed_text": changed_text, "changed_struct": changed_struct})
    return out


def root_members(entry: dict[str, Any], panel: dict[str, Any] | None, models: dict[str, list[dict] | None],
                 notes: Counter) -> tuple[list[dict[str, Any]], dict[str, Any] | None, dict[str, Any] | None]:
    """Members of one root in the fixed order, the initial endpoint and the authored endpoint."""
    initial = original = None
    members: list[dict[str, Any]] = []
    if panel is not None:
        if panel.get("strict_evaluable") is not True:
            notes["panel_not_strictly_evaluable"] += 1
            return [], None, None
        initial, original = panel["initial_endpoint"], panel["original_authored_endpoint"]
        members += members_from(panel["branches"], initial, "panel", panel["_archive"])
    for model in MODELS_67:
        rows = models.get(model)
        if not rows:
            continue
        if not all(r.get("strict_evaluable") is True for r in rows):
            notes[f"{model}_not_strictly_evaluable"] += 1
            continue
        first = rows[0]["initial_endpoint"]
        if any(r["initial_endpoint"]["key_text"] != first["key_text"] or
               r["initial_endpoint"]["key_struct"] != first["key_struct"] for r in rows):
            notes[f"{model}_inconsistent_initial"] += 1
            continue
        if initial is None:
            initial, original = first, rows[0]["original_authored_endpoint"]
        elif first["key_text"] != initial["key_text"] or first["key_struct"] != initial["key_struct"]:
            notes[f"{model}_initial_differs_from_panel"] += 1
            continue
        for r in rows:
            members += members_from(r["branches"], initial, model, "exp67")
    seen, unique = set(), []
    for m in members:
        if m["tactic"] in seen:
            notes["duplicate_tactic_dropped"] += 1
            continue
        seen.add(m["tactic"])
        m["member_id"] = json_sha256([entry["root_id"], m["tactic"]])[:16]
        m["order"] = len(unique)
        unique.append(m)
    return unique, initial, original


def build_stage(stage: str, archives: dict[str, Archive], checkout: dict[str, str]) -> dict[str, Any]:
    c = archives["exp67"]
    entries = c.jsonl(f"inputs/{stage}.jsonl")
    candidates = {(r["root_id"], r["model"]): r for r in c.jsonl(f"candidates/{stage}.jsonl")}
    base = "execution/rows" if stage == "formal" else "preflight/pilot/rows"
    panel: dict[str, dict[str, Any]] = {}
    if stage == "formal":
        for source in ("exp65", "exp66"):
            for key, row in panel_rows(archives[source]).items():
                panel[key] = dict(row, _archive=source)
    notes: Counter = Counter()
    roots, all_pairs = [], []
    for entry in entries:
        p = panel.get(f"{entry['source']}:{entry['source_root_id']}") if stage == "formal" else None
        if stage == "formal" and p is None:
            notes["no_panel_row"] += 1
            continue
        models = {}
        for model in MODELS_67:
            crow = candidates.get((entry["root_id"], model))
            models[model] = model_rows(c, entry, model, crow["chunks"], base) if crow and crow["chunks"] else None
        members, initial, original = root_members(entry, p, models, notes)
        if initial is None:
            continue
        pairs = []
        for a, b in itertools.combinations(members, 2):
            cls = pair_class(a, b)
            if cls is None:
                continue
            pairs.append({"pair_id": json_sha256([entry["root_id"], a["member_id"], b["member_id"]])[:20],
                          "root_id": entry["root_id"], "a": a["member_id"], "b": b["member_id"], "class": cls,
                          "sources": sorted([a["source"], b["source"]])})
        all_pairs += pairs
        roots.append({"entry": entry, "members": members, "initial": initial, "original": original})
    # The sample of the pairs that agree under both keys (formal only).
    both = [p for p in all_pairs if p["class"] == "both"]
    if stage == "formal" and len(both) > BOTH_SAMPLE_MAX:
        keep = {p["pair_id"] for p in sorted(both, key=lambda p: json_sha256([SAMPLE_SEED, p["pair_id"]]))[:BOTH_SAMPLE_MAX]}
    else:
        keep = {p["pair_id"] for p in both}
    selected = [p for p in all_pairs if p["class"] != "both" or p["pair_id"] in keep]
    by_root = defaultdict(list)
    for p in selected:
        by_root[p["root_id"]].append(p)
    root_rows, anchors = [], []
    for r in roots:
        entry, pairs = r["entry"], by_root.get(r["entry"]["root_id"], [])
        if not pairs:
            continue
        used = {x for p in pairs for x in (p["a"], p["b"])}
        members = [m for m in r["members"] if m["member_id"] in used]
        by_id = {m["member_id"]: m for m in members}
        groups: dict[str, dict[str, list[str]]] = {}
        for key in ("text", "struct"):
            in_key = {x for p in pairs if key in CLASS_KEYS[p["class"]] for x in (p["a"], p["b"])}
            g: dict[str, list[str]] = defaultdict(list)
            for m in members:
                if m["member_id"] in in_key:
                    g[m[f"key_{key}"]].append(m["member_id"])
            groups[key] = dict(g)
        anchored: dict[str, list[list[str]]] = defaultdict(list)
        for key, g in groups.items():
            for value, ids in g.items():
                anchored[ids[0]].append([key, value])
        for member_id, keys in anchored.items():
            m = by_id[member_id]
            state = archives[m["archive"]].state(m["raw_state_sha256"])
            anchors.append({"anchor_id": member_id, "root_id": entry["root_id"], "member_id": member_id,
                            "anchors": keys, "source": m["source"], "state": state,
                            "state_sha256": m["raw_state_sha256"]})
        project = checkout.get(entry["slug"])
        root_rows.append({**{k: entry.get(k) for k in ROOT_FIELDS}, "stage": stage, "file": root_file(entry["root_id"]),
                          "project": project, "initial": {k: r["initial"][k] for k in ("key_text", "key_struct", "goal_count")},
                          "original": {k: r["original"][k] for k in ("key_text", "key_struct", "goal_count")},
                          "members": members, "groups": groups,
                          "anchor_of": {key: {value: ids[0] for value, ids in g.items()} for key, g in groups.items()}})
    counts = {
        "roots": len(root_rows), "members": sum(len(r["members"]) for r in root_rows),
        "members_by_source": dict(Counter(m["source"] for r in root_rows for m in r["members"])),
        "pairs_found": dict(Counter(p["class"] for p in all_pairs)),
        "pairs_kept": dict(Counter(p["class"] for p in selected)),
        "pairs_kept_by_sources": dict(Counter(f"{p['class']}|{'+'.join(p['sources'])}" for p in selected)),
        "anchors": len(anchors), "roots_without_project": sum(r["project"] is None for r in root_rows),
        "notes": dict(notes),
    }
    return {"roots": root_rows, "pairs": selected, "anchors": anchors, "counts": counts}


def build(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    receipt_path = root / "frame/receipt.json"
    if receipt_path.exists():
        raise FileExistsError(f"Exp69 frame already built: {receipt_path}")
    paths = {s: find_archive(s, getattr(args, f"{s}_results")) for s in ARCHIVES}
    archives = {s: Archive(s, p) for s, p in paths.items()}
    checkout = archives["exp67"].json("environment/checkout_map.json")["repositories"]
    stages = {s: build_stage(s, archives, checkout) for s in ("pilot", "formal")}
    files = {}
    for stage, value in stages.items():
        for kind in ("roots", "pairs", "anchors"):
            path = root / "frame" / f"{kind}_{stage}.jsonl"
            atomic_jsonl_dump(value[kind], path)
            files[path.name] = file_sha256(path)
    if files != PREDECESSOR["frame_files"]:
        raise ValueError("the rebuilt frame differs from the frame of the first Exp69 root; it must be the same")
    result = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION, "rule": __doc__,
        "archives": {s: {"path": str(p), "sha256": ARCHIVES[s]["sha256"]} for s, p in paths.items()},
        "both_sample": {"maximum": BOTH_SAMPLE_MAX, "seed": SAMPLE_SEED},
        "counts": {s: v["counts"] for s, v in stages.items()}, "files": files,
        "classes": list(CLASSES), "scientific_continuations_executed": 0,
        "same_as_predecessor_frame": True, "predecessor": PREDECESSOR,
    })
    atomic_json_dump(result, receipt_path)
    print(json.dumps({"counts": result["counts"], "files": files}, indent=2))
    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    for source in ARCHIVES:
        parser.add_argument(f"--{source}-results", dest=f"{source}_results")
    return parser.parse_args()


if __name__ == "__main__":
    build(parse_args())
