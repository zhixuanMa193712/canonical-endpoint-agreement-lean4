"""End-to-end test of the Exp69 package with real Lean on tests/ContinuationCases.lean.

It needs `lean` of Lean 4.27.0 on the PATH (elan picks it from tests/lean-toolchain) and no GPU:
the model is replaced by a fixed list of tactics. In a new folder it builds a frame from the
four roots of ContinuationCases.lean (the branches are first executed to obtain their keys,
which stand in for the archived ones), then runs every step for the pilot and the formal stage:
replay, generation, freeze, run, the pilot gate, confirmation, analysis, audit and export. It
checks that the designed violations are found and confirmed. Takes a few minutes.

Usage: python3 tests/pipeline_test.py [--work NEW_DIR] [--lean-bin DIR_WITH_LEAN]
"""
from __future__ import annotations

import argparse
import itertools
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

sys.dont_write_bytecode = True
ORIGINAL = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("--work", help="a folder that does not exist yet (default: a new temporary folder)")
parser.add_argument("--lean-bin", help="folder that holds lean, put first on the PATH")
cli = parser.parse_args()
if cli.work:
    WORK = Path(cli.work).resolve()
    if WORK.exists():
        raise SystemExit(f"{WORK} exists; give a new folder")
    WORK.mkdir(parents=True)
else:
    WORK = Path(tempfile.mkdtemp(prefix="exp69_pipeline_"))
print(f"work folder {WORK}", flush=True)
MZX = WORK / "mzx"
ROOT = MZX / "artifacts/v69/key_continuation"
shutil.copytree(ORIGINAL, MZX / ORIGINAL.name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
PKG = MZX / ORIGINAL.name
PROJECT = WORK / "project"
PROJECT.mkdir()
shutil.copy(PKG / "tests/ContinuationCases.lean", PROJECT / "ContinuationCases.lean")
shutil.copy(PKG / "tests/lean-toolchain", PROJECT / "lean-toolchain")
BIN = WORK / "bin"
BIN.mkdir()
(BIN / "lake").write_text('#!/bin/sh\n# test stand-in for `lake env`\nif [ "$1" = env ]; then shift; exec "$@"; fi\n'
                          'echo "unsupported: lake $*" >&2; exit 2\n')
(BIN / "lake").chmod(0o755)
(MZX / "models/bfs_prover_v2_7b").mkdir(parents=True)
(MZX / "models/bfs_prover_v2_7b/config.json").write_text("{}\n")
path = os.pathsep.join([str(BIN)] + ([cli.lean_bin] if cli.lean_bin else []) + [os.environ["PATH"]])
ENV = dict(os.environ, PATH=path, MZX_ROOT=str(MZX), EXP69_ROOT=str(ROOT), EXP67_MODELS=str(MZX / "models"),
           PYTHONDONTWRITEBYTECODE="1")
os.environ.update(ENV)
sys.path.insert(0, str(PKG))
sys.path.insert(0, str(PKG / "tests"))
import experiment69_protocol as p  # noqa: E402
import run_continuation_cases as cases  # noqa: E402


def run(*args: object, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run([sys.executable, *map(str, args)], cwd=PKG, env=ENV, capture_output=True, text=True)
    print(f"$ {Path(str(args[0])).name} {' '.join(map(str, args[1:]))} rc={proc.returncode}", flush=True)
    if check and proc.returncode != 0:
        print(proc.stdout[-4000:], proc.stderr[-4000:])
        raise SystemExit(f"FAILED {args}")
    return proc


# 1. A frame from the four roots: execute the branches once to obtain their keys.
data = (PROJECT / "ContinuationCases.lean").read_bytes()
source_sha = p.file_sha256(PROJECT / "ContinuationCases.lean")
roots_spec = []
for name, anchor, tactic, decl, branches in cases.CASES:
    start = data.index(anchor.encode()) + len(anchor.encode())
    roots_spec.append({"root_id": f"test:{name}", "source": "test", "arm": "start", "frame": "case_series",
                       "slug": "test/cases", "commit": "0" * 40, "file_path": "ContinuationCases.lean",
                       "source_file_sha256": source_sha, "decl_name": decl, "theorem_id": f"ContinuationCases.lean::{decl}",
                       "rid": name, "target_pos": start, "target_end_pos": start + len(tactic.encode()),
                       "authored_tactic": tactic, "source_root_id": name, "project": str(PROJECT),
                       "tactics": list(dict.fromkeys(t for t, _ in branches))})
probe_dir = WORK / "probe"
frame_roots, frame_pairs, frame_anchors = [], [], []
for spec in roots_spec:
    inp = {"job_id": spec["rid"], "stage": "probe", "kind": "replay", "artifact_root": str(WORK / "probe_root"),
           "root": spec, "branches": [{"member_id": t, "tactic": t, "continuations": []} for t in spec["tactics"]],
           "config_sha256": "probe"}
    probe_dir.mkdir(exist_ok=True)
    (probe_dir / f"{spec['rid']}.in.json").write_text(json.dumps(inp))
    run(PKG / "experiment69_worker.py", "--input", probe_dir / f"{spec['rid']}.in.json", "--output",
        probe_dir / f"{spec['rid']}.json", "--timeout", 900)
    row = p.read_json(probe_dir / f"{spec['rid']}.json")
    initial, original = row["root"]["initial"], row["root"]["original"]
    members = []
    for b in row["branches"]:
        end = b["branch"].get("endpoint")
        if not b["branch"]["ok"] or not end or end["goal_count"] == 0:
            continue
        if end["key_text"] == initial["key_text"] and end["key_struct"] == initial["key_struct"]:
            continue
        members.append({"source": "bfs_prover_v2_7b", "archive": "test", "tactic": b["member_id"], "source_position": len(members),
                        "goal_count": end["goal_count"], "key_text": end["key_text"], "key_struct": end["key_struct"],
                        "raw_state_sha256": end["raw_state_sha256"], "struct_state_sha256": None,
                        "changed_text": end["key_text"] != initial["key_text"],
                        "changed_struct": end["key_struct"] != initial["key_struct"],
                        "member_id": p.json_sha256([spec["root_id"], b["member_id"]])[:16], "order": len(members)})
    pairs = []
    for a, b in itertools.combinations(members, 2):
        cls = p.pair_class(a, b)
        if cls:
            pairs.append({"pair_id": p.json_sha256([spec["root_id"], a["member_id"], b["member_id"]])[:20],
                          "root_id": spec["root_id"], "a": a["member_id"], "b": b["member_id"], "class": cls,
                          "sources": [a["source"], b["source"]]})
    if not pairs:
        continue
    groups = {}
    for key in ("text", "struct"):
        ids = {x for q in pairs if key in p.CLASS_KEYS[q["class"]] for x in (q["a"], q["b"])}
        g = defaultdict(list)
        for m in members:
            if m["member_id"] in ids:
                g[m[f"key_{key}"]].append(m["member_id"])
        groups[key] = dict(g)
    for key, g in groups.items():
        for value, ids in g.items():
            m = next(x for x in members if x["member_id"] == ids[0])
            if all(a["anchor_id"] != ids[0] for a in frame_anchors):
                frame_anchors.append({"anchor_id": ids[0], "root_id": spec["root_id"], "member_id": ids[0],
                                      "anchors": [[key, value]], "source": m["source"], "state_sha256": m["raw_state_sha256"],
                                      "state": p.load_text(WORK / "probe_root", "state_raw", m["raw_state_sha256"])})
    used = {x for q in pairs for x in (q["a"], q["b"])}
    frame_roots.append({**{k: v for k, v in spec.items() if k != "tactics"}, "file": p.root_file(spec["root_id"]),
                        "initial": {k: initial[k] for k in ("key_text", "key_struct", "goal_count")},
                        "original": {k: original[k] for k in ("key_text", "key_struct", "goal_count")},
                        "members": [m for m in members if m["member_id"] in used], "groups": groups,
                        "anchor_of": {k: {v: ids[0] for v, ids in g.items()} for k, g in groups.items()}})
    frame_pairs += pairs
classes = sorted({q["class"] for q in frame_pairs})
print("test frame:", len(frame_roots), "roots,", len(frame_pairs), "pairs,", classes)
assert {"text_only", "struct_only", "both"} <= set(classes), classes
files = {}
for stage in p.STAGES:
    for kind, rows in (("roots", frame_roots), ("pairs", frame_pairs), ("anchors", frame_anchors)):
        target = ROOT / "frame" / f"{kind}_{stage}.jsonl"
        p.atomic_jsonl_dump([dict(r, stage=stage) if kind == "roots" else r for r in rows], target)
        files[target.name] = p.file_sha256(target)
p.atomic_json_dump(p.seal({"version": 1, "test": True, "files": files}), ROOT / "frame/receipt.json")


# 2. A stand-in for the model: fixed tactics chosen by the seed.
class FakeBackend:
    max_positions = None
    vocabulary = ["simp", "exact x", "assumption", "dsimp only", "exact hp", "unfold HAdd.hAdd", "rfl",
                  "exact Nat.add_comm a b"]
    versions = {"fake": True}

    def encode(self, prompt):
        return prompt, len(prompt.split())

    def sample(self, encoded, size, seed):
        return [([(seed + i) % len(self.vocabulary)], True) for i in range(size)]

    def decode(self, tokens):
        return self.vocabulary[tokens[0]]


import generate_exp69  # noqa: E402


def generate(stage: str) -> None:
    args = argparse.Namespace(artifact_root=str(ROOT), model_root=str(MZX / "models"), stage=stage, device="cpu")
    value = generate_exp69.run(args, backend_factory=lambda path, device: FakeBackend())
    assert value["complete"], value


run(PKG / "tests/test_exp69_static.py")
run(PKG / "replay_exp69.py", "--stage", "pilot", "--jobs", 2)
generate("pilot")
assert run(PKG / "freeze_exp69.py", "--stage", "formal", check=False).returncode != 0, "formal before the pilot"
run(PKG / "freeze_exp69.py", "--stage", "pilot")
run(PKG / "run_exp69.py", "--stage", "pilot", "--jobs", 3)
pilot = json.loads(run(PKG / "analyze_exp69.py", "--stage", "pilot").stdout)
print("pilot:", pilot["pilot_go"], pilot["order_check"], pilot["accounting"])
assert pilot["pilot_go"] is True
run(PKG / "audit_exp69.py", "--stage", "pilot")
run(PKG / "replay_exp69.py", "--stage", "formal", "--jobs", 2)
generate("formal")
run(PKG / "freeze_exp69.py", "--stage", "formal")
proc = subprocess.run(["bash", str(PKG / "run_exp69_server_safe.sh"), "run", "formal", "3"], cwd=PKG, env=ENV,
                      capture_output=True, text=True)
print(proc.stdout.strip(), proc.stderr.strip())
pid = int((ROOT / "logs/run-formal.pid").read_text())
while True:
    try:
        os.kill(pid, 0)
        __import__("time").sleep(1)
    except ProcessLookupError:
        break
log = (ROOT / "logs/run-formal.out").read_text()
assert "EXP69-run-formal-DONE" in log, log[-3000:]
run(PKG / "confirm_exp69.py", "--stage", "formal", "--jobs", 3)
formal = json.loads(run(PKG / "analyze_exp69.py", "--stage", "formal", "--full").stdout)
for c in formal["cells"]:
    if c["group"] in ("any", "names", "programs", "model") and c["compared_pairs"]:
        print(f"  {c['key']:6s} {c['class']:11s} {c['group']:8s} {c['violating_pairs']}/{c['compared_pairs']}")
print("confirmation:", formal["confirmation"]["selected"], "selected,", formal["confirmation"]["confirmed"], "confirmed")
print("examples:", sorted(formal["examples"]))
cells = {(c["key"], c["class"], c["group"]): c for c in formal["cells"]}
assert cells[("struct", "struct_only", "names")]["violating_pairs"] > 0, "renamed hypotheses must violate the structural key"
assert cells[("text", "text_only", "model")]["violating_pairs"] > 0, "hidden instances must violate the textual key"
assert cells[("named", "text_only", "model")]["violating_pairs"] > 0, "normalized instances must violate the named key"
assert cells[("text", "both", "any")]["violating_pairs"] == 0, "constructor and apply And.intro agree"
assert formal["confirmation"]["confirmed"] == formal["confirmation"]["selected"] > 0
audit = json.loads(run(PKG / "audit_exp69.py", "--stage", "formal").stdout)
print("audit:", audit["audit_passed"], audit["checks"])
assert audit["audit_passed"] is True
export = run(PKG / "export_exp69.py")
print(export.stdout.strip().splitlines()[-2:])
assert run(PKG / "export_exp69.py", check=False).returncode != 0, "export overwrite must fail"
print("EXP69 PIPELINE TEST PASSED")
