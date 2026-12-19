"""End-to-end test of the Exp71 package with a fake LeanDojo and a fake lake. No Lean is run.

In a fresh folder it builds 20 synthetic theorems, a synthetic "Exp68 results
archive" for them (frozen targets and requalification receipts) and a stand-in
for the Exp70 REPL build. Then it runs every step of the package on a copy of
it: the frame, the requalification of both stages (one formal root's live
initial text differs and is left out), the pilot and its gate, the formal
stage through run_exp71_server_safe.sh (with one interrupted claim and one
theorem that fails to open), recompilation (one control and the proofs ending
in aesop fail), analysis, audit (also after tampering) and export. Takes well
under a minute.

In the copy, constants of experiment71_protocol.py are replaced: the SHA-256
of the Exp68 archive and of its target files, the SHA-256 of the Exp70 REPL
receipt and files, and the expected number of roots. The package itself has no
switch that bypasses a check.

The fake states are built so that the printed text hides a detail that decides
the behaviour, while text and structure together never do (see
lib/fakesem.py). Some states print exactly like an authored state but behave
differently. Tactic timeouts desynchronize the fake session, which then
refuses every request, and a state of one session is refused by another.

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
    WORK = Path(tempfile.mkdtemp(prefix="exp71_fake_"))
print(f"work folder {WORK}")
MZX = WORK / "mzx"
ROOT = MZX / "artifacts/v71/fixed_list_search"
REPL = MZX / "artifacts/v70/structure_key_search/repl"
REPO = WORK / "mathlib4"
(MZX / "exports").mkdir(parents=True)
(REPO / ".git").mkdir(parents=True)
(REPO / "lean-toolchain").write_text("leanprover/lean4:v4.10.0-rc1\n")
shutil.copytree(ORIGINAL, MZX / ORIGINAL.name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
PKG = MZX / ORIGINAL.name
FAKE = PKG / "tests/fake_pipeline"
os.chmod(FAKE / "bin/lake", 0o755)
FORMAL_ROOTS = 16


def replace_once(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        raise SystemExit(f"{path.name}: expected exactly one {old!r}")
    path.write_text(text.replace(old, new), encoding="utf-8")


replace_once(PKG / "experiment71_protocol.py", 'EXPECTED_ROOTS = {"pilot": 4, "formal": 93}',
             f'EXPECTED_ROOTS = {{"pilot": 4, "formal": {FORMAL_ROOTS}}}')

ENV = dict(os.environ, PYTHONPATH=str(FAKE / "lib"), PATH=f"{FAKE / 'bin'}:{os.environ['PATH']}",
           MZX_ROOT=str(MZX), EXP71_ROOT=str(ROOT), EXP71_REPL_ROOT=str(REPL), EXP71_MATHLIB_REPO=str(REPO),
           FAKE_DOJO_SPEC=str(WORK / "spec.json"), PYTHONDONTWRITEBYTECODE="1")
ENV.pop("LEAN_PATH", None)
sys.path.insert(0, str(PKG))
os.environ.update(ENV)
os.environ.pop("LEAN_PATH", None)
import experiment71_protocol as p  # noqa: E402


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


# The static tests run on the package as delivered, not on the copy.
print(run(ORIGINAL / "tests/test_exp71_static.py", cwd=ORIGINAL).stdout.splitlines()[-1])

# ---- synthetic theorems -------------------------------------------------------------------
GENERIC = ["trivial", "simp_all", "simp", "aesop", "rfl", "norm_num", "omega", "linarith", "ring_nf",
           "constructor <;> try assumption", "aesop (config := { maxRuleApplications := 16 })", "constructor"]
PLAN = []  # (name, set, stratum, depth, aesop_finishes, last_step_aesop)
for i in range(4):
    PLAN.append((f"p{i}", "pilot", p.STRATA[i % 2], 2 if i % 2 == 0 else 3, i == 1, False))
for i in range(FORMAL_ROOTS):
    set_name = "exp62_confirmation" if i < 10 else "exp62_unused_qualified"
    PLAN.append((f"t{i:02d}", set_name, p.STRATA[i % 2], 2 if i % 2 == 0 else 3 + i % 3, i % 4 == 1, i == 6))

spec, file_lines, positions = {}, ["import Fake.Prelude", ""], {}
for name, _, _, depth, aesop_finishes, last_aesop in PLAN:
    witness = [f"exact step_{name}_{k}" for k in range(depth)]
    if name == "t03":
        witness[1] = "simp only [a,\n    b]"
    if name == "t07":
        witness[0] = "ring_nf"  # a near copy that is an authored step stays in the panel
    if last_aesop:
        witness[-1] = "aesop"
    spec[name] = {"witness": witness, "aesop_finishes": aesop_finishes, "structure_fails": name == "t05",
                  "live_text_differs": name == "t09"}
    start = len(file_lines) + 1
    file_lines.append(f"theorem {name} : True := by")
    for tactic in witness:
        file_lines.extend(("  " + tactic).split("\n"))
    positions[name] = ([start, 1], [len(file_lines), len(file_lines[-1]) + 1])
    file_lines.append("")
(WORK / "spec.json").write_text(json.dumps(spec))
(REPO / "Fake").mkdir()
(REPO / "Fake/Basic.lean").write_text("\n".join(file_lines) + "\n")
sys.path.insert(0, str(FAKE / "lib"))
import fakesem  # noqa: E402  (reads the spec)


def recorded_key(name, state):
    """The text key as "Exp68" recorded it (before the live change of t09)."""
    return p.text_key(fakesem.text(name, state).replace(" (changed)", ""))


targets = {"pilot": [], "formal": []}
receipts68 = {}
for name, set_name, stratum, depth, _, _ in PLAN:
    witness = spec[name]["witness"]
    panel = GENERIC + [t for t in witness if t not in GENERIC]
    target = p.seal({
        "target_id": p.json_sha256(["fake", name])[:24], "theorem_id": f"Fake/Basic.lean::{name}",
        "file_path": "Fake/Basic.lean", "full_name": name, "set": set_name, "stratum": stratum,
        "repo_commit": p.REPO_COMMIT, "candidate_panel": panel, "candidate_panel_sha256": p.json_sha256(panel),
        "authored_witness_depth": depth, "authored_witness_tactics": witness,
        "live_initial_endpoint_key": recorded_key(name, (0, 0, None, 0)),
        "live_witness_next_tactic_by_endpoint": {recorded_key(name, (k, 0, None, 0)): t for k, t in enumerate(witness)},
        "benchmark_start": positions[name][0], "benchmark_end": positions[name][1],
        "protocol_version": p.EXP68["protocol_version"], "version": 1,
    })
    targets["pilot" if set_name == "pilot" else "formal"].append(target)
    steps = [{"step_index": k, "tactic": t, "kind": "proof_finished" if k == depth - 1 else "tactic_state",
              "terminal": k == depth - 1, "before_endpoint_key": recorded_key(name, (k, 0, None, 0)),
              "after_endpoint_key": None if k == depth - 1 else recorded_key(name, (k + 1, 0, None, 0))}
             for k, t in enumerate(witness)]
    receipts68[target["target_id"]] = p.seal({"target_id": target["target_id"], "qualification_gate": True,
                                              "live_witness_steps": steps})


def write_exp68_archive(path):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for stage in ("pilot", "formal"):
            prefix = f"{p.EXP68['prefix']}{stage}/"
            raw = "".join(json.dumps(t, ensure_ascii=False, sort_keys=True) + "\n" for t in targets[stage]).encode()
            z.writestr(prefix + "frozen/targets.jsonl", raw)
            z.writestr(prefix + "frozen/design.json", json.dumps(p.seal({
                "protocol_version": p.EXP68["protocol_version"], "stage": stage, "roots": len(targets[stage]),
                "targets_sha256": hashlib.sha256(raw).hexdigest(),
                "root_order": [t["target_id"] for t in targets[stage]],
                "budgets": {"maximum_expanded_nodes": p.MAX_EXPANDED_NODES, "maximum_search_depth": p.MAX_SEARCH_DEPTH,
                            "maximum_tactic_invocations": p.MAX_TACTIC_INVOCATIONS}})))
        for target_id, receipt in receipts68.items():
            z.writestr(f"{p.EXP68['prefix']}requalification/receipts/{target_id}.json", json.dumps(receipt))
    return {stage: hashlib.sha256("".join(json.dumps(t, ensure_ascii=False, sort_keys=True) + "\n"
                                          for t in targets[stage]).encode()).hexdigest() for stage in targets}


ARCHIVE = MZX / "exports" / p.EXP68["results_name"]
target_shas = write_exp68_archive(ARCHIVE)
protocol = PKG / "experiment71_protocol.py"
replace_once(protocol, p.EXP68["results_sha256"], p.file_sha256(ARCHIVE))
for stage in ("pilot", "formal"):
    replace_once(protocol, p.EXP68_TARGETS_SHA256[stage], target_shas[stage])

# ---- a stand-in for the Exp70 REPL build (Exp71 uses that build unchanged) ----------------
files = {"src/Exp70Structure.lean": b"-- stand-in structure encoder\n", "src/Exp70Repl.lean": b"-- stand-in REPL\n",
         "lib/Exp70Structure.olean": b"fake olean of Exp70Structure\n", "lib/Exp70Repl.olean": b"fake olean of Exp70Repl\n"}
for name, data in files.items():
    (REPL / name).parent.mkdir(parents=True, exist_ok=True)
    (REPL / name).write_bytes(data)
p.atomic_json_dump(p.seal({
    "schema": "experiment70-repl-build-v1", "version": 1, "protocol_version": "experiment70-structure-key-search-v1",
    "fake": True, "mathlib_repo": str(REPO),
    "lean_version": "Lean (version 4.10.0-rc1, x86_64-unknown-linux-gnu, commit fake, Release)",
    "original_repl_sha256": "0" * 64, "original_repl_is_reference": False, "reference_repl_sha256": "0" * 64,
    "patch_lines": {"removed": 0, "added": 0}, "package_structure_source_sha256": "0" * 64,
    "files": [{"path": n, "bytes": len(d), "sha256": hashlib.sha256(d).hexdigest()} for n, d in files.items()],
    "selftests": {}, "selftests_passed": True}), REPL / "receipt.json")
replace_once(protocol, p.EXP70_REPL["receipt_sha256"], p.file_sha256(REPL / "receipt.json"))
for name, data in files.items():
    replace_once(protocol, p.EXP70_REPL["files"][name], hashlib.sha256(data).hexdigest())
# The same values in this process, for the in-process checks at the end.
p.EXP68["results_sha256"] = p.file_sha256(ARCHIVE)
p.EXP68_TARGETS_SHA256.update(target_shas)
p.EXP70_REPL["receipt_sha256"] = p.file_sha256(REPL / "receipt.json")
p.EXP70_REPL["files"] = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}

# ---- frame and requalification -----------------------------------------------------------
frame = json.loads(run(PKG / "build_exp71_frame.py").stdout)
assert frame["pilot"]["roots"] == 4 and frame["formal"]["roots"] == FORMAL_ROOTS, frame
assert run(PKG / "build_exp71_frame.py", check=False).returncode != 0, "the frame must not be overwritten"
frame_formal = {t["full_name"]: t for t in p.read_jsonl(ROOT / "frame/targets_formal.jsonl")}
assert "ring_nf" in frame_formal["t07"]["candidate_panel"] and "ring_nf" not in frame_formal["t00"]["candidate_panel"]
assert all(not (set(p.REMOVED_GENERIC_TACTICS) - {"ring_nf"}) & set(t["candidate_panel"]) for t in frame_formal.values())
assert frame_formal["t00"]["candidate_panel"] == [t for t in frame_formal["t00"]["exp68_candidate_panel"]
                                                   if t not in p.REMOVED_GENERIC_TACTICS]
r = run(PKG / "freeze_exp71.py", "--stage", "pilot", check=False)
assert r.returncode != 0, "a freeze before the requalification must fail"
for stage in ("pilot", "formal"):
    run(PKG / "requalify_exp71.py", "--stage", stage)
requal = p.read_json(ROOT / "requalification/formal/summary.json")
t09 = next(t["target_id"] for t in targets["formal"] if t["full_name"] == "t09")
assert [e["target_id"] for e in requal["excluded"]] == [t09] and requal["excluded"][0]["reason"] == \
    "initial_text_key_differs", requal["excluded"]
assert requal["qualified"] == FORMAL_ROOTS - 1
r = run(PKG / "freeze_exp71.py", "--stage", "formal", check=False)
assert r.returncode != 0 and "pilot" in (r.stdout + r.stderr), "formal freeze before the pilot must fail"
olean = REPL / "lib/Exp70Repl.olean"
saved = olean.read_bytes()
olean.write_bytes(b"changed\n")
assert run(PKG / "freeze_exp71.py", "--stage", "pilot", check=False).returncode != 0, "a changed REPL must stop the freeze"
olean.write_bytes(saved)

# ---- pilot -------------------------------------------------------------------------------
run(PKG / "freeze_exp71.py", "--stage", "pilot")
assert run(PKG / "freeze_exp71.py", "--stage", "pilot", check=False).returncode != 0, "refreeze must fail"
olean.write_bytes(b"changed\n")
assert run(PKG / "run_exp71.py", "--stage", "pilot", check=False).returncode != 0, "a changed REPL must stop the run"
olean.write_bytes(saved)
assert not (ROOT / "pilot/execution").exists(), "no job may start with a changed REPL"
run(PKG / "run_exp71.py", "--stage", "pilot")
run(PKG / "recompile_exp71.py", "--stage", "pilot", "--jobs", "3")
pilot = json.loads(run(PKG / "analyze_exp71.py", "--stage", "pilot").stdout)
print("pilot:", json.dumps({k: pilot[k] for k in ("pilot_go", "operational_failure_jobs", "struct_key_unavailable")}))
assert pilot["pilot_go"] is True
assert json.loads(run(PKG / "audit_exp71.py", "--stage", "pilot").stdout)["audit_passed"] is True

# ---- formal stage ------------------------------------------------------------------------
run(PKG / "freeze_exp71.py", "--stage", "formal")
design = p.read_json(ROOT / "formal/frozen/design.json")
assert design["roots"] == FORMAL_ROOTS - 1 and t09 not in design["root_order"]
jobs = p.read_jsonl(ROOT / "formal/frozen/jobs.jsonl")
victim = next(j for j in jobs if j["target_id"] == design["root_order"][2] and j["policy"] == "sibling_text")
p.atomic_json_dump({"interrupted": True}, ROOT / "formal/execution/claims" / f"{victim['job_id']}.json")
env_fail = dict(ENV, FAKE_FAIL_THEOREM="t08")
proc = subprocess.run(["bash", str(PKG / "run_exp71_server_safe.sh"), "formal", "3"], cwd=PKG, env=env_fail,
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
assert "EXP71-formal-DONE" in log, log[-3000:]
print([line for line in log.splitlines() if "END" in line or "DONE" in line])
formal = json.loads(run(PKG / "analyze_exp71.py", "--stage", "formal", "--full").stdout)
audit = json.loads(run(PKG / "audit_exp71.py", "--stage", "formal").stdout)
print("audit:", audit["audit_passed"], audit["checks"], audit["root_problems"], audit["replay_problems"],
      audit["recompilation_problems"])
n_roots = FORMAL_ROOTS - 1
assert audit["audit_passed"] is True and audit["searches_replayed"] == 7 * n_roots - 8
export = json.loads(run(PKG / "export_exp71.py").stdout)
print("export:", export)
assert run(PKG / "export_exp71.py", check=False).returncode != 0, "export overwrite must fail"

dec = formal["decisions"]
print(json.dumps({
    "decisions": formal["decision_labels"], "search_level": formal["search_level_decision_labels"],
    "integrity": formal["integrity_checks"], "failures": formal["operational_failure_jobs"],
    "struct_key_unavailable": formal["struct_key_unavailable"],
    "against_full": {name: {"verified_losses": dec[name]["verified"]["coverage"]["losses"],
                            "search_losses": dec[name]["search"]["coverage"]["losses"],
                            "gains": dec[name]["verified"]["coverage"]["gains"],
                            "mean_saving": dec[name]["efficiency"]["paired_mean_full_minus_policy_tactic_invocations"]}
                     for name in p.PRUNING_POLICIES},
    "theorem1": {k: {x: v[x] for x in ("roots_checked", "roots_with_a_timeout_or_restart", "prediction_holds", "counts")}
                 for k, v in formal["theorem1_predictions"].items()},
    "comparisons": {name: {k: v for k, v in value.items() if k != "differing_roots"}
                    for name, value in formal["key_comparisons"].items()},
    "exposure": formal["exposure"],
    "restarts": {m["policy"]: [m["tactic_timeouts"], m["session_restarts"], m["replayed_tactic_invocations"],
                               m["session_restart_limit_stops"]] for m in formal["policy_metrics"]},
}, indent=1))

# ---- what the test checks ----------------------------------------------------------------
paired = p.read_jsonl(ROOT / "formal/analysis/paired_root_metrics.jsonl")
by_name = {r["theorem_id"].split("::")[1]: r for r in paired}
assert all(formal["integrity_checks"].values())
assert formal["operational_failure_jobs"] == 8, formal["operational_failure_jobs"]
assert by_name["t06"]["control_verified"] is False and by_name["t06"]["sibling_both_verified_loss"] is True
assert by_name["t08"]["full_operational_failure"] is True and by_name["t08"]["global_both_verified_loss"] is True
victim_row = next(r for r in paired if r["target_id"] == victim["target_id"])
assert victim_row["sibling_text_operational_failure"] is True and victim_row["sibling_text_verified_loss"] is True
# Siblings equal in text and structure behave alike in this fake: sibling_both loses only at the root that failed
# to open, and, after recompilation, at the root whose control fails.
assert dec["sibling_both"]["search"]["coverage"]["losses"] == 1, dec["sibling_both"]["search"]["coverage"]
assert dec["sibling_both"]["verified"]["coverage"]["losses"] == 2, dec["sibling_both"]["verified"]["coverage"]
# Theorem 1: where full solves without timeouts, sibling_both solves with no more calls and the same proof.
t1 = formal["theorem1_predictions"]["sibling_both"]
assert t1["prediction_holds"] is True and t1["roots_checked"] > 0, t1
# The text key hides structure here, and the divergent choice is made somewhere.
assert formal["key_comparisons"]["sibling_both_vs_sibling_text"]["children_dropped_by_b_with_other_structure"] > 0
assert formal["key_comparisons"]["sibling_text_divergent_vs_sibling_text"][
    "roots_where_a_kept_a_member_other_than_the_first"] > 0
assert formal["exposure"]["full"]["children_text_equal_to_ancestor_with_other_structure"] > 0
# Timeouts happened, every one was followed by a fresh session before the next tactic, and the fake session
# (which refuses requests after a timeout and states of another session) never refused one.
metrics = {m["policy"]: m for m in formal["policy_metrics"]}
assert sum(m["tactic_timeouts"] for m in metrics.values()) > 0
assert sum(m["session_restarts"] for m in metrics.values()) > 0
assert sum(m["replayed_tactic_invocations"] for m in metrics.values()) > 0
# The authored step is placed by the both key: at a shadow (same text as an authored state, another structure)
# the text map would have placed it, the both map does not.
shadow_nodes = 0
texts = {t["target_id"]: t for t in p.read_jsonl(ROOT / "formal/frozen/targets.jsonl")}
for job in jobs:
    row = p.read_json(ROOT / "formal/execution/jobs" / f"{job['job_id']}.json")
    target = texts[job["target_id"]]
    for t in row.get("transition_rows") or []:
        assert t["tactic"] in target["candidate_panel"]
        assert t["tactic"] not in p.REMOVED_GENERIC_TACTICS or t["tactic"] in target["authored_witness_tactics"]
        if t["candidate_position_executed"] == 0 and t["parent_endpoint_key"] in target[
                "live_witness_next_tactic_by_endpoint"] and p.both_key(t["parent_endpoint_key"], t[
                "parent_struct_key"]) not in target["live_witness_next_tactic_by_both"]:
            shadow_nodes += 1
assert shadow_nodes > 0, "no node printed like an authored state with another structure"
print(f"shadow nodes expanded: {shadow_nodes}")
print("FAKE PIPELINE CHECKS PASSED")

# ---- in-process checks -------------------------------------------------------------------
import analyze_exp71 as an  # noqa: E402

data = an.load(ROOT, "formal")


def audit_fails_with(path, edit, expect):
    """Edit one sealed receipt, expect the audit to fail in ``expect``, restore it."""
    backup = path.read_bytes()
    value = p.read_json(path)
    edit(value)
    value.pop("record_sha256", None)
    p.atomic_json_dump(p.seal(value), path)
    bad = json.loads(run(PKG / "audit_exp71.py", "--stage", "formal", check=False).stdout)
    path.write_bytes(backup)
    assert bad["audit_passed"] is False and bad["checks"][expect] is False, (expect, bad["checks"])
    return bad


unit_path = sorted((ROOT / "formal/recompile/units").glob("*.json"))[0]
bad = audit_fails_with(unit_path, lambda v: v.update(verified=not v["verified"]), "recompilations_consistent")
print("tampered verdict:", list(bad["recompilation_problems"].values())[:1])

replays = [(t, data["by_root"][t]) for t in design["root_order"]]
rows2 = next(rows for _, rows in replays if rows["full"].get("sibling_duplicates_text", 0) > 0
             and rows["sibling_text"].get("operational_failure") is not True
             and rows["full"].get("tactic_invocations") != rows["sibling_text"].get("tactic_invocations"))
full_row, text_row = rows2["full"], rows2["sibling_text"]


def relabel(value):
    kept = {k: value[k] for k in ("job", "job_id", "policy", "pruning_key", "input_identity_sha256")}
    value.clear()
    value.update(full_row)
    value.update(kept)


bad = audit_fails_with(ROOT / "formal/execution/jobs" / f"{text_row['job_id']}.json", relabel,
                       "searches_replayed_as_their_policy")
print("relabelled search:", next(iter(bad["replay_problems"].values()))[:2])

key_row = next(rows["sibling_both"] for _, rows in replays if any(
    t.get("struct_key") for t in rows["sibling_both"].get("transition_rows") or []))


def other_key(value):
    row = next(t for t in value["transition_rows"] if t.get("struct_key"))
    row["struct_key"] = p.STRUCTURE_KEY_PREFIX + "0" * 32


bad = audit_fails_with(ROOT / "formal/execution/jobs" / f"{key_row['job_id']}.json", other_key,
                       "searches_replayed_as_their_policy")
print("changed structure key:", next(iter(bad["replay_problems"].values()))[:1])

restart_row = next(row for _, rows in replays for row in rows.values() if int(row.get("session_restarts", 0)) > 0
                   and row.get("operational_failure") is not True)


def same_session(value):
    for t in value["transition_rows"]:
        t["session_generation"] = 0


bad = audit_fails_with(ROOT / "formal/execution/jobs" / f"{restart_row['job_id']}.json", same_session,
                       "searches_replayed_as_their_policy")
print("tactic after a timeout in the same session:", next(iter(bad["replay_problems"].values()))[:1])
assert json.loads(run(PKG / "audit_exp71.py", "--stage", "formal").stdout)["audit_passed"] is True
print("FAKE IN-PROCESS CHECKS PASSED")
