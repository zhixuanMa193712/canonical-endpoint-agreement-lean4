"""End-to-end test of the Exp73 package without Lean and without a GPU.

A copy of the package runs every step on three small fake repositories, with a stand-in for
`lake env lean` (bin/lake, answering with fakesem.py) and a stand-in for BFS-Prover-V2: the
pool from fake archives of Exp63, Exp65 and Exp66, the qualification, both stages (roots,
generation, measurement, pairs, anchors, freeze, run, the pilot gate, confirmation, analysis),
the three follow-ups (with a fake Exp69 archive), the audit and the export. It checks the
designed cases (strict pairs with a hidden difference, idle steps, numbering seen only by the
old normalization, failed qualifications), that the audit fails on two tampered copies, and the
decision rule on synthetic counts. The Lean test cases of the pilot freeze need real Lean and
are replaced here by a stub. Takes about a minute.

Usage: python3 tests/fake_pipeline/harness.py [--work NEW_DIR]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import shutil
import sys
import tempfile
import zipfile
from argparse import Namespace
from collections import Counter
from pathlib import Path

sys.dont_write_bytecode = True
ORIGINAL = Path(__file__).resolve().parents[2]
parser = argparse.ArgumentParser()
parser.add_argument("--work", help="a folder that does not exist yet (default: a new temporary folder)")
cli = parser.parse_args()
WORK = Path(cli.work).resolve() if cli.work else Path(tempfile.mkdtemp(prefix="exp73_fake_"))
WORK.mkdir(parents=True, exist_ok=True)
print(f"work folder {WORK}", flush=True)
MZX = WORK / "mzx"
ROOT = MZX / "artifacts/v73/strict_key_new_states"
shutil.copytree(ORIGINAL, MZX / ORIGINAL.name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
PKG = MZX / ORIGINAL.name
BIN = PKG / "tests/fake_pipeline/bin"
(BIN / "lake").chmod(0o755)
os.environ.update({"PATH": os.pathsep.join([str(BIN), os.environ["PATH"]]), "MZX_ROOT": str(MZX),
                   "EXP73_ROOT": str(ROOT), "EXP73_MODELS": str(MZX / "models"), "PYTHONDONTWRITEBYTECODE": "1"})
sys.path.insert(0, str(PKG))
sys.path.insert(0, str(PKG / "tests/fake_pipeline"))

import experiment73_protocol as p  # noqa: E402
import fakesem  # noqa: E402

JOBS = 4


def check(condition: bool, label: str) -> None:
    if not condition:
        raise AssertionError(label)
    print(f"ok  {label}", flush=True)


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def write_zip(path: Path, files: dict[str, str]) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        for name, text in files.items():
            z.writestr(name, text)
    return path


# ---------------------------------------------------------------------------
# Fake repositories and archives

SLUGS = ["alpha/one", "beta/two", "gamma/three"]
repos, mapping, theorems = [], {}, {}
for slug in SLUGS:
    project = WORK / "repos" / p.safe_slug(slug)
    project.mkdir(parents=True)
    text = f"-- {slug}\n" + "x" * 2000 + "\n"
    (project / "Main.lean").write_text(text, encoding="utf-8")
    mapping[slug] = str(project)
    commit = sha(slug)[:40]
    repos.append({"slug": slug, "frame": "strict_frame", "commit": commit, "subdir": ".",
                  "toolchain": p.TARGET_TOOLCHAIN, "url": f"https://example.invalid/{slug}"})
    rows = []
    for i in range(12):
        name = f"T{i}" + ("_FAILQ" if i == 3 else "_notfound" if i == 4 else "")
        pos = 100 + 20 * i + (1 if i == 9 else 0)
        rows.append({"slug": slug, "commit": commit, "file_path": "Main.lean", "full_name": name,
                     "theorem_id": sha(f"{slug}|{name}"), "rid": sha(f"{slug}|{name}")[:20], "target_pos": str(pos),
                     "target_end_pos": str(pos + 4), "authored_tactic": "simp", "source_file_sha256": sha(text),
                     "trace_root_state_sha256": sha(name)})
    theorems[slug] = rows

exp65 = write_zip(WORK / "exp65_fix1.zip", {
    p.ARCHIVES["exp65_fix1"]["prefix"] + "frame/repositories.json": json.dumps(repos),
    p.ARCHIVES["exp65_fix1"]["prefix"] + "frame/roots.json": json.dumps(
        [{"slug": s, "file_path": "Main.lean", "full_name": r["full_name"]} for s in SLUGS for r in theorems[s][:2]])})
pool_lines = []
for slug in SLUGS:
    for r in theorems[slug][5:]:
        for k in range(2):
            pos = int(r["target_pos"]) + 7 + 2 * k
            if r["full_name"] == "T8" and k == 0:
                pos = 949  # fails its qualification in the fake
            pool_lines.append({"slug": slug, "commit": r["commit"], "file_path": "Main.lean", "decl_name": r["full_name"],
                               "theorem_id": sha(f"66|{slug}|{r['full_name']}"), "theorem_key": sha(r["full_name"]),
                               "rid": sha(f"66|{slug}|{r['full_name']}|{k}")[:20], "target_pos": str(pos),
                               "target_end_pos": str(pos + 3), "authored_tactic": "simp",
                               "source_file_sha256": r["source_file_sha256"], "step": "3", "stratum": "steps_3_5",
                               "selection_key": f"{k}" + sha(f"{slug}{r['full_name']}{k}")[1:],
                               "enumerated_root_state": "..."})
exp66 = write_zip(WORK / "exp66_fix1.zip", {
    p.ARCHIVES["exp66_fix1"]["prefix"] + "frame/roots.json": json.dumps(
        [{"slug": s, "file_path": "Main.lean", "decl_name": theorems[s][2]["full_name"]} for s in SLUGS]),
    p.ARCHIVES["exp66_fix1"]["prefix"] + "frame/spares.json": "[]",
    p.ARCHIVES["exp66_fix1"]["prefix"] + "pool/pool.jsonl": "".join(json.dumps(x) + "\n" for x in pool_lines)})
exp63 = write_zip(WORK / "exp63.zip", {
    p.ARCHIVES["exp63"]["prefix"] + f"screening/frames/{p.safe_slug(s)}.jsonl":
        "".join(json.dumps(r) + "\n" for r in theorems[s]) for s in SLUGS})
for key, path in (("exp63", exp63), ("exp65_fix1", exp65), ("exp66_fix1", exp66)):
    p.ARCHIVES[key]["sha256"] = p.file_sha256(path)

p.atomic_json_dump({"repositories": mapping}, ROOT / "environment/checkout_map.json")
p.atomic_json_dump(p.seal({"checkout_map_sha256": p.file_sha256(ROOT / "environment/checkout_map.json"),
                           "repositories_verified": len(mapping), "fake": True}),
                   ROOT / "environment/preparation.json")
(MZX / "models/bfs_prover_v2_7b").mkdir(parents=True)
(MZX / "models/bfs_prover_v2_7b/config.json").write_text("{}\n")

import analyze_exp73 as an  # noqa: E402
import audit_exp73  # noqa: E402
import build_exp73_pairs  # noqa: E402
import build_exp73_pool  # noqa: E402
import confirm_exp73  # noqa: E402
import export_exp73  # noqa: E402
import followup_exp73  # noqa: E402
import freeze_exp73  # noqa: E402
import freeze_exp73_roots  # noqa: E402
import generate_exp73  # noqa: E402
import measure_exp73  # noqa: E402
import qualify_exp73  # noqa: E402
import run_exp73  # noqa: E402

MODEL_SHA = generate_exp73.model_files(MZX / "models/bfs_prover_v2_7b")["files_sha256"]
VOCAB = ["simp", "aesop", "norm_num", "ring", "ring_nf", "intro x", "intro y", "omega", "linarith", "decide",
         "simp_all", "exact h", "sorry", "#eval 1", "nlinarith [sq_nonneg (x)]", "", "intro x -- c"]


class FakeBackend:
    versions = {"fake": True}
    max_positions = 4096

    def encode(self, prompt):
        return prompt, max(1, len(prompt) // 4)

    def sample(self, encoded, size, seed):
        rng = random.Random(seed)
        return [([rng.randrange(len(VOCAB))], True) for _ in range(size)]

    def decode(self, tokens):
        return VOCAB[tokens[0]]


def stub_cases(out_dir):
    return {"continuation_cases_matched": True, "prefix_cases_agree": True, "matched": True,
            "stdout_tail": "fake pipeline: the Lean cases need real Lean", "stderr_tail": ""}


freeze_exp73.run_cases = stub_cases
A = str(ROOT)


def generate(stage: str, what: str) -> dict:
    return generate_exp73.run(Namespace(artifact_root=A, model_root=str(MZX / "models"), stage=stage, what=what,
                                        device="cpu"), lambda path, device: FakeBackend(), MODEL_SHA)


def stage_steps(stage: str) -> None:
    value = generate(stage, "roots")
    check(value["complete"], f"{stage}: the generation at the roots is complete")
    m = measure_exp73.measure(Namespace(artifact_root=A, stage=stage, jobs=JOBS, timeout=600))
    check(m["execution_complete"], f"{stage}: every root measured")
    pairs = build_exp73_pairs.build(Namespace(artifact_root=A, stage=stage))
    check(all(pairs["pairs_kept"].get(c) for c in p.CLASSES), f"{stage}: pairs of all three classes ({pairs['pairs_kept']})")
    check(max(s["pairs_kept"].get("strict", 0) for s in p.read_jsonl(ROOT / "frame" / stage / "root_status.jsonl")
              if s["evaluable"]) <= p.PAIRS_PER_ROOT["strict"], f"{stage}: at most 8 strict pairs per state")
    check(generate(stage, "anchors")["complete"], f"{stage}: the generation at the anchors is complete")
    design = freeze_exp73.freeze(Namespace(artifact_root=A, stage=stage))
    check(design["jobs"] > 0, f"{stage}: frozen with {design['jobs']} jobs")
    r = run_exp73.run(Namespace(artifact_root=A, stage=stage, jobs=JOBS, timeout=600))
    check(r["execution_complete"], f"{stage}: every continuation job ran")


# ---------------------------------------------------------------------------
# Pool, qualification, pilot

pool = build_exp73_pool.build(Namespace(artifact_root=A, exp63=str(exp63), exp65_fix1=str(exp65), exp66_fix1=str(exp66)))
check(pool["starts"] == 3 * 9 and pool["theorems_with_middle_steps"] == 3 * 7,
      "the pool leaves out the theorems of Exp65 and Exp66")
q = qualify_exp73.qualify(Namespace(artifact_root=A, starts=5, jobs=JOBS, timeout=600))
check(q["reasons"].get("start:authored_endpoint_differs") == 3 and q["reasons"].get("start:target_not_found") == 3,
      "a root whose authored step reaches another state, or whose target is missing, does not qualify")
check(q["reasons"].get("middle:authored_endpoint_differs", 0) >= 1 and q["middles_qualified"] == q["starts_qualified"],
      "a failed middle step is replaced by the next one of its theorem")
roots = freeze_exp73_roots.freeze(Namespace(artifact_root=A, stage="pilot", starts=16))
check(roots["roots"] == 3 * 2 * 2 and set(roots["by_arm"]) <= {"start", "other", "middle"},
      "the pilot roots: 2 theorems of each pilot repository, each with a middle step")
stage_steps("pilot")
pilot = an.analyze(ROOT, "pilot")
check(pilot["pilot_go"] is True and pilot["order_check"]["differences"] == 0 and pilot["order_check"]["compared_steps"] > 0,
      "the pilot passes its gate: forward and reverse runs agree")
check(pilot["expected_formal"] is not None, "the pilot projects the formal number of states")

# ---------------------------------------------------------------------------
# Formal stage

try:
    freeze_exp73_roots.freeze(Namespace(artifact_root=A, stage="formal", starts=6))
    raise AssertionError("formal roots beyond the qualification must be refused")
except ValueError:
    check(True, "the formal roots cannot exceed the qualified number")
formal_roots = freeze_exp73_roots.freeze(Namespace(artifact_root=A, stage="formal", starts=5))
check(formal_roots["roots"] > 0 and not {r["root_id"] for r in p.read_jsonl(ROOT / "frame/pilot/roots.jsonl")}
      & {r["root_id"] for r in p.read_jsonl(ROOT / "frame/formal/roots.jsonl")}, "the formal roots exclude the pilot roots")
stage_steps("formal")
c = confirm_exp73.confirm(Namespace(artifact_root=A, stage="formal", jobs=JOBS, timeout=600))
check(c["complete"] and c["selected"] > 0, f"failures selected and executed again in isolation ({c['selected']})")
formal = an.analyze(ROOT, "formal")
prim = formal["primary"]
check(prim["states"] > 0 and prim["failing_states"] > 0 and prim["decision"] == "insufficient_information",
      f"primary: {prim['failing_states']} of {prim['states']} states fail; too few states for a decision")
check(prim["failing_states_with_idle"] >= prim["failing_states"], "idle steps are counted separately")
cells = {(x["class"], x["comparison"]): x for x in formal["cells"] if x["group"] == "any"}
instances = Counter((i["class"], i["comparison"]) for i in p.read_jsonl(ROOT / "analysis/formal/failures.jsonl"))
check(instances[("strict", "text69")] > instances[("strict", "text")],
      "the old normalization separates results that differ only in numbering")
check(cells[("struct_only", "struct")]["failing_pairs"] > 0, "structure alone fails on hypothesis names")
check(formal["confirmation"]["confirmed"] == formal["confirmation"]["selected"], "every selected failure repeats in isolation")
check(any(k.startswith("strict|") for k in formal["examples"]), "a confirmed example of the strict comparison is reported")

# ---------------------------------------------------------------------------
# Follow-ups, with a fake Exp69 archive


def exp69_archive() -> Path:
    prefix = p.ARCHIVES["exp69_fix1"]["prefix"]
    files: dict[str, str] = {}
    roots, pairs, jobs, violations = [], [], [], []
    member_tactics = ["simp", "norm_num", "aesop", "ring", "ring_nf"]
    programs_probes = list(p.PROGRAMS) + p.probe_tactics(["h"])
    for slug, t in ((slug, t) for slug in SLUGS for t in theorems[slug][:2]):
        pos = int(t["target_pos"])
        start = fakesem.root_state("Main.lean" + t["full_name"], pos)
        root_id = f"exp65:strict_frame:{t['rid']}"
        members, branches = [], []
        for tactic in member_tactics:
            s, err = fakesem.run(start, tactic)
            if err:
                continue
            raw, struct, named, goals = fakesem.render(s)
            keys = p.endpoint_keys(raw, struct, named, goals)
            mid = sha(f"{root_id}|{tactic}")[:16]
            files[prefix + f"content_store/state_raw/{keys['raw_state_sha256'][:2]}/{keys['raw_state_sha256']}.txt"] = raw
            members.append({"member_id": mid, "tactic": tactic, "key_text": keys["key_text69"],
                            "key_struct": keys["key_struct"], "raw_state_sha256": keys["raw_state_sha256"],
                            "goal_count": goals, "state": s})
            steps = []
            for c in programs_probes:
                s2, err2 = fakesem.run(s, c)
                rec = fakesem.record(c, s2, err2, False)
                step = {"tactic": c, "ok": fakesem.ok(rec)}
                if step["ok"]:
                    k2 = p.endpoint_keys(rec["afterText"], rec["afterStruct"], rec["afterNamed"], rec["goalCount"])
                    step["endpoint"] = {"key_text": k2["key_text69"], "key_struct": k2["key_struct"],
                                        "raw_state_sha256": k2["raw_state_sha256"], "goal_count": rec["goalCount"]}
                    files[prefix + f"content_store/state_raw/{k2['raw_state_sha256'][:2]}/{k2['raw_state_sha256']}.txt"] = \
                        rec["afterText"]
                steps.append(step)
            branches.append({"member_id": mid, "continued": True, "continuations": steps})
        job_id = sha(f"job|{root_id}")[:24]
        jobs.append({"job_id": job_id, "order": "forward", "branches": [{"member_id": b["member_id"]} for b in branches]})
        files[prefix + f"execution/formal/rows/{job_id}.json"] = json.dumps(p.seal({"job_id": job_id, "branches": branches}))
        by_tactic = {m["tactic"]: m for m in members}
        for a, b, cls in (("simp", "norm_num", "both"), ("ring", "ring_nf", "text_only")):
            if a not in by_tactic or b not in by_tactic:
                continue
            ma, mb = by_tactic[a], by_tactic[b]
            pair_id = sha(f"{root_id}|{a}|{b}")[:20]
            pairs.append({"pair_id": pair_id, "root_id": root_id, "class": cls, "a": ma["member_id"], "b": mb["member_id"],
                          "sources": ["panel", "panel"]})
            sa = {s["tactic"]: s for s in branches[members.index(ma)]["continuations"]}
            sb = {s["tactic"]: s for s in branches[members.index(mb)]["continuations"]}
            for c in programs_probes:
                kind = None
                if sa[c]["ok"] != sb[c]["ok"]:
                    kind = "success_differs"
                elif sa[c]["ok"] and sa[c]["endpoint"]["key_text"] != sb[c]["endpoint"]["key_text"]:
                    kind = "result_differs"
                if kind:
                    violations.append({"pair_id": pair_id, "root_id": root_id, "class": cls, "key": "text",
                                       "group": "programs", "tactic": c, "kind": kind, "a": ma["member_id"],
                                       "b": mb["member_id"]})
        roots.append({"root_id": root_id, "slug": slug, "commit": t["commit"], "file_path": "Main.lean",
                      "source_file_sha256": t["source_file_sha256"], "decl_name": t["full_name"],
                      "theorem_id": t["theorem_id"], "target_pos": t["target_pos"], "target_end_pos": t["target_end_pos"],
                      "project": "/elsewhere", "arm": "start",
                      "members": [{k: v for k, v in m.items() if k != "state"} for m in members]})
    files[prefix + "frame/roots_formal.jsonl"] = "".join(json.dumps(r) + "\n" for r in roots)
    files[prefix + "frozen/formal/pairs.jsonl"] = "".join(json.dumps(x) + "\n" for x in pairs)
    files[prefix + "frozen/formal/jobs.jsonl"] = "".join(json.dumps(x) + "\n" for x in jobs)
    files[prefix + "analysis/formal/violations.jsonl"] = "".join(json.dumps(x) + "\n" for x in violations)
    return write_zip(WORK / "exp69_fix1.zip", files)


exp69 = exp69_archive()
p.ARCHIVES["exp69_fix1"]["sha256"] = p.file_sha256(exp69)
two = followup_exp73.followup(Namespace(artifact_root=A, study="twostep", exp69=None, jobs=JOBS, timeout=600))
check(two["complete"] and two["checked"].get("ready", 0) > 0, f"twostep: composed steps reach the recorded states ({two['checked']})")
loaded = followup_exp73.exp69_load(exp69)
kinds = Counter(followup_exp73.harmless_kind(loaded, v) for v in loaded["violations"])
check(kinds["idle"] > 0 and kinds["numbering"] > 0 and kinds[None] > 0,
      f"Exp69 text failures are told apart: idle, numbering and others ({dict(kinds)})")
push1 = followup_exp73.followup(Namespace(artifact_root=A, study="push1", exp69=str(exp69), jobs=JOBS, timeout=600))
check(push1["complete"] and set(push1["origins"]) <= {"idle", "numbering"} and push1["checked"].get("ready", 0) == push1["items"],
      f"push1: the idle and numbering failures of Exp69 are followed ({push1['origins']}, {push1['checked']})")
push2 = followup_exp73.followup(Namespace(artifact_root=A, study="push2", exp69=None, jobs=JOBS, timeout=600))
check(push2["complete"] and push2["items"] > 0, f"push2: a second step after push1 ({push2['items']} items)")
fol = an.analyze_followups(ROOT)
check(all(fol["studies"][s] is not None for s in followup_exp73.STUDIES) and "push_diverged_within_two_steps" in fol,
      "the follow-ups are analysed")

# ---------------------------------------------------------------------------
# Audit, tampering, decision rule, export

result = audit_exp73.audit(ROOT)
check(result["audit_passed"] is True, "the independent audit passes")
bad = WORK / "bad_primary"
shutil.copytree(ROOT, bad)
s = p.read_json(bad / "analysis/formal/summary.json")
s.pop("record_sha256")
s["primary"]["failing_states"] -= 1
p.atomic_json_dump(p.seal(s), bad / "analysis/formal/summary.json")
r = audit_exp73.audit(bad)
check(r["checks"]["primary_reconstructed"] is False and not r["audit_passed"], "the audit fails on a changed primary count")
bad = WORK / "bad_keys"
shutil.copytree(ROOT, bad)
job = p.read_jsonl(bad / "measure/formal/jobs.jsonl")[0]
row_path = bad / "measure/formal/rows" / f"{job['job_id']}.json"
row = p.read_json(row_path)
for b in row["branches"]:
    if b["branch"]["ok"] and b["branch"].get("endpoint") and b["branch"]["endpoint"]["goal_count"]:
        b["branch"]["endpoint"]["key_text"] = "0" * 64
        break
row.pop("record_sha256")
p.atomic_json_dump(p.seal(row), row_path)
r = audit_exp73.audit(bad)
check(r["checks"]["keys_recomputed"] is False and not r["audit_passed"], "the audit fails on a changed key")

synthetic = [{"class": "strict", "complete": True, "root_id": f"r{i}", "slug": f"s{i % 7}", "arm": "start",
              "comparisons": {"strict": {"any": {"compared": 5, "failures": []}}}} for i in range(600)]
check(an.primary(synthetic)["decision"] == "pass", "600 states without failure pass")
synthetic[0]["comparisons"]["strict"]["any"]["failures"] = [{"tactic": "x", "kind": "result_differs"}]
synthetic[1]["comparisons"]["strict"]["any"]["failures"] = [{"tactic": "x", "kind": "idle"}]
dec = an.primary(synthetic)
check(dec["decision"] == "pass" and dec["failing_states"] == 1 and dec["failing_states_with_idle"] == 2,
      f"one failing state of 600 passes (bound {dec['upper_one_sided_95']:.4f}); idle steps do not count")
for i in range(2, 5):
    synthetic[i]["comparisons"]["strict"]["any"]["failures"] = [{"tactic": "x", "kind": "success_differs"}]
check(an.primary(synthetic)["decision"] == "fail", "four failing states of 600 fail the 1% bound")
check(an.primary(synthetic[:299])["decision"] == "insufficient_information", "299 states give no decision")

exported = export_exp73.export(Namespace(artifact_root=A, out_dir=str(MZX / "exports"), allow_failed_audit=False))
with zipfile.ZipFile(exported["archive"]) as z:
    check("EXP73_EXPORT_MANIFEST.json" in z.namelist(), "the export holds the root, the code and a manifest")
print("EXP73 FAKE PIPELINE PASSED", flush=True)
