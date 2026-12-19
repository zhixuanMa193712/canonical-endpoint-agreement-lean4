"""End-to-end test of the Exp72 package with a fake LeanDojo, a fake lake and a fake generator. No Lean, no GPU.

In a fresh folder it builds 24 synthetic theorems with a synthetic "LeanDojo
Benchmark" (two of them in a synthetic "Exp62 frame", one without a tactic
proof, one whose proof is not a by block), a stand-in for the Exp70 REPL
build and a stand-in model folder. Then it runs every step of the package on
a copy of it: the frame, the qualification (one theorem does not open), the
pilot and its gate, the formal stage through run_exp72_server_safe.sh (with
one interrupted claim, one theorem that fails to open, and a generator server
that dies once and must be replaced), recompilation, analysis, audit (also
after tampering) and export.

Correction fix1. In the formal stage Lean also crashes on one root in its first
expansion (all three policies at the same call), crashes on another root at a
deeper state, and on a third root times out and then gives other structure
keys in the fresh session (session_replay_mismatch). The audit must pass. Then
a copy of the package stands for the corrected package: its fix1 module names
this package as the one it corrects, and its changed files differ. It makes
the fix1 root of the formal run and analyses, audits and exports it.

In the copy, constants of experiment72_protocol.py are replaced: the SHA-256
of the benchmark, of the Exp62 archive, of the Exp70 REPL receipt and files and
of the model files, the size of the Exp62 frame, the numbers of roots, and the
generator backend (the fake one in lib/fakegen.py). The package itself has no
switch that bypasses a check.

Usage: python3 tests/fake_pipeline/harness.py [--work NEW_DIR]
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

sys.dont_write_bytecode = True
ORIGINAL = Path(__file__).resolve().parents[2]
parser = argparse.ArgumentParser()
parser.add_argument("--work", help="a folder that does not exist yet (default: a new temporary folder)")
cli = parser.parse_args()
if cli.work:
    WORK = Path(cli.work).resolve()
    if WORK.exists():
        raise SystemExit(f"{WORK} exists; give a new folder")
    WORK.mkdir(parents=True)
else:
    WORK = Path(tempfile.mkdtemp(prefix="exp72_fake_"))
print(f"work folder {WORK}")
MZX = WORK / "mzx"
ROOT = MZX / "artifacts/v72/reprover_best_first_r4"
REPL = MZX / "artifacts/v70/structure_key_search/repl"
REPO = WORK / "mathlib4"
MODEL = MZX / "models/reprover_byt5_small"
(MZX / "exports").mkdir(parents=True)
(REPO / ".git").mkdir(parents=True)
(REPO / "lean-toolchain").write_text("leanprover/lean4:v4.10.0-rc1\n")
shutil.copytree(ORIGINAL, MZX / ORIGINAL.name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
PKG = MZX / ORIGINAL.name
FAKE = PKG / "tests/fake_pipeline"
os.chmod(FAKE / "bin/lake", 0o755)
PILOT, FORMAL = 2, 12

ENV = dict(os.environ, PYTHONPATH=str(FAKE / "lib"), PATH=f"{FAKE / 'bin'}:{os.environ['PATH']}",
           MZX_ROOT=str(MZX), EXP72_ROOT=str(ROOT), EXP72_REPL_ROOT=str(REPL), EXP72_MATHLIB_REPO=str(REPO),
           EXP72_MODEL_DIR=str(MODEL), EXP72_GENERATOR_PYTHON=sys.executable,
           FAKE_DOJO_SPEC=str(WORK / "spec.json"), PYTHONDONTWRITEBYTECODE="1")
ENV.pop("LEAN_PATH", None)
sys.path.insert(0, str(PKG))
os.environ.update(ENV)
os.environ.pop("LEAN_PATH", None)
import experiment72_protocol as p  # noqa: E402

protocol = PKG / "experiment72_protocol.py"


def replace_once(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        raise SystemExit(f"{path.name}: expected exactly one {old!r}")
    path.write_text(text.replace(old, new), encoding="utf-8")


def run(*args, check=True, env=None, cwd=None):
    started = time.time()
    proc = subprocess.run([sys.executable, *map(str, args)], cwd=cwd or PKG, env=env or ENV, capture_output=True,
                          text=True)
    tail = (proc.stdout + proc.stderr).strip().splitlines()
    print(f"$ {Path(str(args[0])).name} {' '.join(map(str, args[1:]))}  [{time.time() - started:.1f}s rc={proc.returncode}]")
    if check and proc.returncode != 0:
        print("\n".join(tail[-40:]))
        raise SystemExit(f"FAILED: {args}")
    return proc


print(run(ORIGINAL / "tests/test_exp72_static.py", cwd=ORIGINAL).stdout.splitlines()[-1])

# ---- synthetic theorems, benchmark and Exp62 frame ------------------------------------------
spec, file_lines, rows = {}, ["import Fake.Prelude", ""], []
names = [f"b{i:02d}" for i in range(24)]
for i, name in enumerate(names):
    depth = 2 + i % 3
    witness = [f"exact step_{name}_{k}" for k in range(depth)]
    spec[name] = {"witness": witness, "aesop_finishes": i % 5 == 1, "structure_fails": False}
    start = len(file_lines) + 1
    if name == "b03":
        file_lines.append(f"theorem {name} : True := trivial")
    else:
        file_lines.append(f"theorem {name} : True := by")
        for tactic in witness:
            file_lines.append("  " + tactic)
    rows.append({"url": "https://example.invalid/mathlib4", "commit": p.REPO_COMMIT, "file_path": "Fake/Basic.lean",
                 "full_name": name, "start": [start, 1], "end": [len(file_lines), len(file_lines[-1]) + 1],
                 "traced_tactics": [] if name == "b02" else [{"tactic": t} for t in witness]})
    file_lines.append("")
(WORK / "spec.json").write_text(json.dumps(spec))
(REPO / "Fake").mkdir()
(REPO / "Fake/Basic.lean").write_text("\n".join(file_lines) + "\n")
bench = MZX / p.BENCHMARK_RELATIVE
bench.parent.mkdir(parents=True)
bench.write_text(json.dumps(rows))
replace_once(protocol, p.BENCHMARK_SHA256, p.file_sha256(bench))
archive62 = MZX / "exports" / p.EXP62["results_name"]
with zipfile.ZipFile(archive62, "w") as z:
    z.writestr(p.EXP62["prefix"] + "frozen/candidate_frame.jsonl",
               "".join(json.dumps({"file_path": "Fake/Basic.lean", "full_name": n}) + "\n" for n in ("b00", "b01")))
replace_once(protocol, p.EXP62["results_sha256"], p.file_sha256(archive62))
replace_once(protocol, '"frame_rows": 192,', '"frame_rows": 2,')
replace_once(protocol, 'ROOTS = {"pilot": 8, "formal": 640}', f'ROOTS = {{"pilot": {PILOT}, "formal": {FORMAL}}}')

# ---- stand-ins for the Exp70 REPL build and the model folder -------------------------------
files = {"src/Exp70Structure.lean": b"-- stand-in structure encoder\n", "src/Exp70Repl.lean": b"-- stand-in REPL\n",
         "lib/Exp70Structure.olean": b"fake olean of Exp70Structure\n", "lib/Exp70Repl.olean": b"fake olean of Exp70Repl\n"}
for name, data in files.items():
    (REPL / name).parent.mkdir(parents=True, exist_ok=True)
    (REPL / name).write_bytes(data)
p.atomic_json_dump(p.seal({
    "schema": "experiment70-repl-build-v1", "version": 1, "fake": True,
    "lean_version": "Lean (version 4.10.0-rc1, x86_64-unknown-linux-gnu, commit fake, Release)",
    "files": [{"path": n, "bytes": len(d), "sha256": hashlib.sha256(d).hexdigest()} for n, d in files.items()],
    "selftests_passed": True}), REPL / "receipt.json")
replace_once(protocol, p.EXP70_REPL["receipt_sha256"], p.file_sha256(REPL / "receipt.json"))
for name, data in files.items():
    replace_once(protocol, p.EXP70_REPL["files"][name], hashlib.sha256(data).hexdigest())
MODEL.mkdir(parents=True)
(MODEL / "model.safetensors").write_bytes(b"fake weights\n")
(MODEL / "config.json").write_text("{}\n")
replace_once(protocol, p.GENERATOR["files_sha256"], p.model_files(MODEL)["files_sha256"])
replace_once(protocol, 'GENERATOR_BACKEND = "experiment72_generator_backend:TransformersBackend"',
             'GENERATOR_BACKEND = "fakegen:FakeBackend"')

# ---- frame and qualification -------------------------------------------------------------
frame = json.loads(run(PKG / "build_exp72_frame.py").stdout)
assert frame["left_out"] == {"in_exp62_frame": 2, "no_traced_tactic": 1, "proof_not_a_located_by_block": 1}, frame
assert frame["candidates"] == 20 and frame["ranked"] == 20
assert run(PKG / "build_exp72_frame.py", check=False).returncode != 0, "the frame must not be overwritten"
ranked = p.read_jsonl(ROOT / "frame/ranked.jsonl")
fail_q = ranked[3]["full_name"]
run(PKG / "qualify_exp72.py", env=dict(ENV, FAKE_FAIL_THEOREM=fail_q))
qual = p.read_json(ROOT / "qualification/summary.json")
assert [r["rank"] for r in qual["left_out"]] == [4] and qual["roots"] == {"pilot": PILOT, "formal": FORMAL}, qual
assert qual["walked"] == PILOT + FORMAL + 1
r = run(PKG / "freeze_exp72.py", "--stage", "formal", check=False)
assert r.returncode != 0 and "pilot" in (r.stdout + r.stderr), "formal freeze before the pilot must fail"
saved = (MODEL / "model.safetensors").read_bytes()
(MODEL / "model.safetensors").write_bytes(b"other weights\n")
assert run(PKG / "freeze_exp72.py", "--stage", "pilot", check=False).returncode != 0, "other model files must stop the freeze"
(MODEL / "model.safetensors").write_bytes(saved)

pre = run(PKG / "preflight_generator_exp72.py")
assert '"distinct"' in pre.stdout and len(list((ROOT / "preflight").glob("generator_*.json"))) == 1
assert not (ROOT / "pilot").exists(), "the preflight writes no proposal file"

# ---- pilot -------------------------------------------------------------------------------
run(PKG / "freeze_exp72.py", "--stage", "pilot")
assert run(PKG / "freeze_exp72.py", "--stage", "pilot", check=False).returncode != 0, "refreeze must fail"
run(PKG / "run_exp72.py", "--stage", "pilot")
run(PKG / "recompile_exp72.py", "--stage", "pilot", "--jobs", "3")
pilot = json.loads(run(PKG / "analyze_exp72.py", "--stage", "pilot").stdout)
print("pilot:", json.dumps({k: pilot[k] for k in ("pilot_go", "operational_failure_jobs", "proposal_consistency")}))
assert pilot["pilot_go"] is True
assert json.loads(run(PKG / "audit_exp72.py", "--stage", "pilot").stdout)["audit_passed"] is True

# ---- formal stage ------------------------------------------------------------------------
run(PKG / "freeze_exp72.py", "--stage", "formal")
design = p.read_json(ROOT / "formal/frozen/design.json")
jobs = p.read_jsonl(ROOT / "formal/frozen/jobs.jsonl")
targets = {t["target_id"]: t for t in p.read_jsonl(ROOT / "formal/frozen/targets.jsonl")}
victim = next(j for j in jobs if j["target_id"] == design["root_order"][1] and j["policy"] == "text")
p.atomic_json_dump({"interrupted": True}, ROOT / "formal/execution/claims" / f"{victim['job_id']}.json")
fail_root = targets[design["root_order"][4]]["full_name"]
marker = WORK / "generator_died"
crash_first = targets[design["root_order"][6]]["full_name"]
crash_deep = targets[design["root_order"][8]]["full_name"]
drift = targets[design["root_order"][10]]["full_name"]
env_formal = dict(ENV, FAKE_FAIL_THEOREM=fail_root, FAKE_GENERATOR_EXIT_ONCE=f"25:{marker}",
                  FAKE_CRASH=f"{crash_first}|linarith|0;{crash_deep}|simp_all|1",
                  FAKE_TIMEOUT=f"{drift}|trivial|1", FAKE_DRIFT=drift)
proc = subprocess.run(["bash", str(PKG / "run_exp72_server_safe.sh"), "formal", "3"], cwd=PKG, env=env_formal,
                      capture_output=True, text=True)
print(proc.stdout.strip(), proc.stderr.strip())
pid = int((ROOT / "logs/formal.pid").read_text())
while True:
    try:
        os.kill(pid, 0)
        time.sleep(0.5)
    except ProcessLookupError:
        break
log = (ROOT / "logs/formal.log").read_text()
assert "EXP72-formal-DONE" in log, log[-3000:]
print([line for line in log.splitlines() if "END" in line or "DONE" in line or "generator" in line])
formal = json.loads(run(PKG / "analyze_exp72.py", "--stage", "formal", "--full").stdout)
audit = json.loads(run(PKG / "audit_exp72.py", "--stage", "formal").stdout)
print("audit:", audit["audit_passed"], audit["checks"], audit["root_problems"], audit["replay_problems"],
      audit["recompilation_problems"], audit["searches_not_replayed"])
failed_jobs = formal["operational_failure_jobs"]
assert audit["audit_passed"] is True, audit
export = json.loads(run(PKG / "export_exp72.py").stdout)
print("export:", export)
assert run(PKG / "export_exp72.py", check=False).returncode != 0, "export overwrite must fail"

metrics = {m["policy"]: m for m in formal["policy_metrics"]}
print(json.dumps({
    "decision": formal["decision_label"], "search_level": formal["search_level_decision_label"],
    "integrity": formal["integrity_checks"], "failures": failed_jobs,
    "against_none": {k: {"losses": v["verified"]["coverage"]["losses"],
                         "denominator": v["verified"]["coverage"]["coverage_denominator"],
                         "gains": v["verified"]["coverage"]["gains"],
                         "mean_saving": v["efficiency"]["paired_mean_none_minus_policy_tactic_invocations"]}
                     for k, v in formal["decisions"].items()},
    "text_vs_both": {k: v for k, v in formal["text_vs_both"].items() if k != "differing_roots"},
    "proposals": {k: v for k, v in formal["proposal_consistency"].items() if k != "problems"},
    "policies": {k: {x: m[x] for x in ("solved_roots", "tactic_invocations", "expansions", "merged_children",
                                       "merged_children_with_other_structure", "blocked_proposals", "stops",
                                       "proposal_files_generated", "proposal_files_reused")}
                 for k, m in metrics.items()},
}, indent=1))

# ---- what the test checks ----------------------------------------------------------------
assert all(formal["integrity_checks"].values()), formal["integrity_checks"]
assert formal["proposal_consistency"]["consistent"] is True
starts = sorted((ROOT / "formal/generator").glob("start_*.json"))
assert marker.exists() and len(starts) == 2, "the generator died once and a second server was started"
stops = [r.get("stop_reason") for t in design["root_order"] for r in [
    p.read_json(ROOT / "formal/execution/jobs" / f"{j['job_id']}.json") for j in jobs if j["target_id"] == t]]
assert stops.count("generator_failure") == 1, stops
assert stops.count("prior_attempt_interrupted_without_receipt") == 1
assert sum(s == "dojo_initialization_or_worker_exception" for s in stops) == 3, stops
by_theorem = {targets[t]["full_name"]: [p.read_json(ROOT / "formal/execution/jobs" / f"{j['job_id']}.json")
                                        for j in jobs if j["target_id"] == t] for t in design["root_order"]}
first = by_theorem[crash_first]
assert [r["stop_reason"] for r in first] == ["operational_failure_during_tactic"] * 3 and len(
    {r["tactic_invocations"] for r in first}) == 1 and all(r["expansions"] == 1 for r in first), first
assert any(r["stop_reason"] == "operational_failure_during_tactic" and r["expansions"] > 1
           for r in by_theorem[crash_deep]), [r["stop_reason"] for r in by_theorem[crash_deep]]
assert any(r["stop_reason"] == "session_replay_mismatch" and r.get("initial_endpoint_key") is None
           and int(r.get("tactic_invocations", 0)) > 0 for r in by_theorem[drift]), [r["stop_reason"] for r in by_theorem[drift]]
assert failed_jobs == sum(s in ("generator_failure", "prior_attempt_interrupted_without_receipt",
                                "dojo_initialization_or_worker_exception", "operational_failure_during_tactic",
                                "session_replay_mismatch") for s in stops), (failed_jobs, stops)
sup = formal["supplementary_post_hoc"]
first_id = next(t for t in design["root_order"] if targets[t]["full_name"] == crash_first)
fail_id = next(t for t in design["root_order"] if targets[t]["full_name"] == fail_root)
assert sorted(sup["roots_excluded_before_divergence"]) == sorted([first_id, fail_id]), sup["roots_excluded_before_divergence"]
assert audit["searches_not_replayed"] and all(u["stop_reason"] in (
    "dojo_initialization_or_worker_exception", "session_replay_mismatch", "prior_attempt_interrupted_without_receipt")
    for u in audit["searches_not_replayed"]), audit["searches_not_replayed"]
assert audit["checks"]["supplementary_reconstructed"] is True
assert metrics["text"]["merged_children_with_other_structure"] > 0, "the fake must hide structure behind text"
assert metrics["both"]["merged_children_with_other_structure"] == 0
assert metrics["none"]["merged_children"] == 0
assert all(m["blocked_proposals"] > 0 for m in metrics.values()), "sorry must be blocked"
assert metrics["none"]["proposal_files_reused"] > 0 and metrics["both"]["proposal_files_reused"] > 0
assert metrics["none"]["expansions"] >= metrics["both"]["expansions"] - 5
print("FAKE PIPELINE CHECKS PASSED")


# ---- in-process checks -------------------------------------------------------------------
def audit_fails_with(path, edit, expect, reseal=True):
    backup = path.read_bytes()
    value = p.read_json(path)
    edit(value)
    if reseal:
        value.pop("record_sha256", None)
        value = p.seal(value)
    p.atomic_json_dump(value, path)
    bad = json.loads(run(PKG / "audit_exp72.py", "--stage", "formal", check=False).stdout)
    path.write_bytes(backup)
    assert bad["audit_passed"] is False and bad["checks"][expect] is False, (expect, bad["checks"])
    return bad


receipts = {(j["target_id"], j["policy"]): p.read_json(ROOT / "formal/execution/jobs" / f"{j['job_id']}.json")
            for j in jobs}
good = [r for r in receipts.values() if r.get("operational_failure") is not True and r.get("expansion_rows")]
# a proposal file changed after the searches used it
row = next(r for r in good if r["policy"] == "both")
pfile = p.proposal_path(ROOT, "formal", row["target_id"], row["expansion_rows"][0]["text_key"])
bad = audit_fails_with(pfile, lambda v: v.update(scores=list(reversed(v["scores"]))),
                       "searches_replayed_as_their_policy")
print("changed proposal file:", next(iter(bad["replay_problems"].values()))[:1])
# a search that merged where its policy does not: the both receipt relabelled as text
both_row = next(r for r in good if r["policy"] == "both" and receipts[(r["target_id"], "text")].get(
    "operational_failure") is not True and r["tactic_invocations"] != receipts[(r["target_id"], "text")]["tactic_invocations"])
text_row = receipts[(both_row["target_id"], "text")]


def relabel(value):
    kept = {k: value[k] for k in ("job", "job_id", "policy", "merge_key", "input_identity_sha256")}
    value.clear()
    value.update(both_row)
    value.update(kept)


bad = audit_fails_with(ROOT / "formal/execution/jobs" / f"{text_row['job_id']}.json", relabel,
                       "searches_replayed_as_their_policy")
print("relabelled search:", next(iter(bad["replay_problems"].values()))[:2])
# a tactic not taken in proposal order
order_row = next(r for r in good if len(r["transition_rows"]) > 3)


def swap(value):
    a, b = value["transition_rows"][1], value["transition_rows"][2]
    a["tactic"], b["tactic"] = b["tactic"], a["tactic"]


bad = audit_fails_with(ROOT / "formal/execution/jobs" / f"{order_row['job_id']}.json", swap,
                       "searches_replayed_as_their_policy")
print("tactics out of order:", next(iter(bad["replay_problems"].values()))[:1])
unit_path = sorted((ROOT / "formal/recompile/units").glob("*.json"))[0]
bad = audit_fails_with(unit_path, lambda v: v.update(verified=not v["verified"]), "recompilations_consistent")
print("tampered verdict:", list(bad["recompilation_problems"].values())[:1])
assert json.loads(run(PKG / "audit_exp72.py", "--stage", "formal").stdout)["audit_passed"] is True
print("FAKE IN-PROCESS CHECKS PASSED")


# ---- correction fix1: the fix1 root of a run frozen with an earlier package ---------------------
sys.path.insert(0, str(PKG))
import experiment72_fix1 as fx  # noqa: E402

NEW = MZX / (PKG.name + "_new")
shutil.copytree(PKG, NEW, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
for name, first_sha in fx.CHANGED_FILES.items():
    replace_once(NEW / "experiment72_fix1.py", first_sha, p.file_sha256(PKG / name))
    with (NEW / name).open("a", encoding="utf-8") as handle:
        handle.write("\n<!-- fix1 test: corrected -->\n" if name.endswith(".md") else "\n# fix1 test: corrected\n")
FIXED = ROOT.with_name(ROOT.name + "_fix1")
before = {str(x.relative_to(ROOT)): p.file_sha256(x) for x in ROOT.rglob("*") if x.is_file()}
r = run(NEW / "analyze_exp72.py", "--stage", "formal", "--artifact-root", ROOT, check=False)
assert r.returncode != 0 and "fix1" in (r.stdout + r.stderr), "the corrected package must refuse a root that is not a fix1 root"
made = run(NEW / "make_fix1_root_exp72.py")
print(made.stdout.strip().splitlines()[-1])
assert run(NEW / "make_fix1_root_exp72.py", check=False).returncode != 0, "an existing fix1 root is never overwritten"
receipt = p.read_json(FIXED / "fix/fix1_receipt.json")
assert sorted(receipt["not_copied"]) == sorted(str(x.relative_to(ROOT)) for x in ROOT.rglob("*")
                                             if x.is_file() and str(x.relative_to(ROOT)).startswith(("formal/analysis/", "formal/audit/")))
assert not (FIXED / "formal/analysis").exists() and not (FIXED / "formal/audit").exists()
fixed = json.loads(run(NEW / "analyze_exp72.py", "--stage", "formal", "--full").stdout)
assert fixed["fix1_receipt_sha256"] == p.file_sha256(FIXED / "fix/fix1_receipt.json")
assert fixed["decision_label"] == formal["decision_label"] and fixed["decisions"] == formal["decisions"]
assert fixed["supplementary_post_hoc"] == formal["supplementary_post_hoc"]
assert run(NEW / "analyze_exp72.py", "--stage", "pilot", check=False).returncode != 0, "a fix1 root is analysed for formal only"
fixed_audit = json.loads(run(NEW / "audit_exp72.py", "--stage", "formal").stdout)
assert fixed_audit["audit_passed"] is True and all(fixed_audit["checks"][k] for k in (
    "analysis_belongs_to_fix1_root", "fix1_copies_unchanged", "fix1_copies_equal_first_root")), fixed_audit["checks"]
exported = json.loads(run(NEW / "export_exp72.py", "--out-dir", WORK / "exports_fix1").stdout)
with zipfile.ZipFile(exported["archive"]) as z:
    members = set(z.namelist())
assert Path(exported["archive"]).name == fx.EXPORT_NAME
assert f"artifacts/v72/{FIXED.name}/fix/fix1_receipt.json" in members
assert f"code/{NEW.name}/experiment72_fix1.py" in members and f"code/{NEW.name}/make_fix1_root_exp72.py" in members
after = {str(x.relative_to(ROOT)): p.file_sha256(x) for x in ROOT.rglob("*") if x.is_file()}
assert after == before, "the first root is only read"
bad = WORK / "bad_fix1"
shutil.copytree(FIXED, bad)
row_file = sorted((bad / "formal/execution/jobs").glob("*.json"))[0]
row_file.write_text(row_file.read_text(encoding="utf-8") + " ", encoding="utf-8")
assert run(NEW / "analyze_exp72.py", "--stage", "formal", "--artifact-root", bad, check=False).returncode != 0, \
    "the analysis must refuse a fix1 root whose copied files changed"
bad_audit = json.loads(run(NEW / "audit_exp72.py", "--stage", "formal", "--artifact-root", bad, check=False).stdout)
assert bad_audit["checks"]["fix1_copies_unchanged"] is False and bad_audit["audit_passed"] is False
print("FAKE FIX1 CHECKS PASSED")
