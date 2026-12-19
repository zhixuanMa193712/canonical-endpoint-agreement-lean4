"""End-to-end test of the Exp68 package with a fake LeanDojo and a fake lake. No Lean is run.

It builds a synthetic frame of 20 theorems in a fresh folder, then runs every
step of the package on it: requalification (one root differs from its "Exp62"
receipt and must be excluded), the pilot and its gate, the formal stage through
run_exp68_server_safe.sh (with one interrupted claim and one theorem that fails
to open), recompilation (one control and the proofs ending in aesop fail),
analysis, audit (also after tampering) and export. Takes a few seconds.

Usage: python3 tests/fake_pipeline/harness.py [--work NEW_DIR] [--exp62-results ZIP]
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.dont_write_bytecode = True
ORIGINAL = Path(__file__).resolve().parents[2]
parser = argparse.ArgumentParser()
parser.add_argument("--work", help="a folder that does not exist yet (default: a new temporary folder)")
parser.add_argument("--exp62-results", help="the Exp62 fix1 results zip (default: MZX/exports/ or MZX/)")
cli = parser.parse_args()
if cli.work:
    WORK = Path(cli.work).resolve()
    if WORK.exists():
        raise SystemExit(f"{WORK} exists; give a new folder")
    WORK.mkdir(parents=True)
else:
    WORK = Path(tempfile.mkdtemp(prefix="exp68_fake_"))
mzx_default = Path(os.environ.get("MZX_ROOT", ORIGINAL.parent))
name62 = "experiment62_multistep_solvable_search_fix1_results.zip"
EXP62_ZIP = Path(cli.exp62_results) if cli.exp62_results else next(
    (c for c in (mzx_default / "exports" / name62, mzx_default / name62) if c.is_file()), None)
if EXP62_ZIP is None or not EXP62_ZIP.is_file():
    raise SystemExit("the Exp62 fix1 results zip was not found; pass --exp62-results")
EXP62_ZIP = EXP62_ZIP.resolve()
print(f"work folder {WORK}")
MZX = WORK / "mzx"
ROOT = MZX / "artifacts/v68/search_policies"
REPO = WORK / "mathlib4"
(MZX / "exports").mkdir(parents=True)
os.symlink(EXP62_ZIP, MZX / "exports" / EXP62_ZIP.name)
(REPO / ".git").mkdir(parents=True)
(REPO / "lean-toolchain").write_text("leanprover/lean4:v4.10.0-rc1\n")
shutil.copytree(ORIGINAL, MZX / ORIGINAL.name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
PKG = MZX / ORIGINAL.name
FAKE = PKG / "tests/fake_pipeline"

ENV = dict(os.environ, PYTHONPATH=str(FAKE / "lib"), PATH=f"{FAKE / 'bin'}:{os.environ['PATH']}",
           MZX_ROOT=str(MZX), EXP68_ROOT=str(ROOT), EXP68_MATHLIB_REPO=str(REPO),
           FAKE_DOJO_SPEC=str(WORK / "spec.json"), PYTHONDONTWRITEBYTECODE="1")
sys.path.insert(0, str(PKG))
os.environ.update(ENV)
import experiment68_protocol as p  # noqa: E402

GENERIC = ["trivial", "simp_all", "simp", "aesop", "rfl", "norm_num", "omega", "linarith"]
PLAN = []  # (name, set, stratum, depth, aesop_finishes, last_step_aesop, phase)
for i in range(4):
    PLAN.append((f"p{i}", "pilot", p.STRATA[i % 2], 2 if i % 2 == 0 else 3, i == 1, False, "pilot"))
for i in range(16):
    set_name = "exp62_confirmation" if i < 10 else "exp62_unused_qualified"
    stratum = p.STRATA[i % 2]
    depth = 2 if i % 2 == 0 else 3 + i % 3
    PLAN.append((f"t{i:02d}", set_name, stratum, depth, i % 4 == 1, i == 6,
                 "confirmation" if set_name == "exp62_confirmation" else "exp68_unused"))

spec, file_lines, positions = {}, ["import Fake.Prelude", ""], {}
for name, _, _, depth, aesop_finishes, last_aesop, _ in PLAN:
    witness = [f"exact step_{name}_{k}" for k in range(depth)]
    if name == "t03":
        witness[1] = "simp only [a,\n    b]"
    if last_aesop:
        witness[-1] = "aesop"
    spec[name] = {"witness": witness, "aesop_finishes": aesop_finishes}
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


def key(name, state):
    return p.endpoint_key(fakesem.text(name, state))


targets = {"pilot": [], "formal": []}
for name, set_name, stratum, depth, _, _, phase in PLAN:
    witness = spec[name]["witness"]
    panel = GENERIC + [t for t in witness if t not in GENERIC]
    target = {
        "target_id": p.json_sha256(["fake", name])[:24], "theorem_id": f"Fake/Basic.lean::{name}",
        "file_path": "Fake/Basic.lean", "full_name": name, "set": set_name, "stratum": stratum, "phase": phase,
        "candidate_panel": panel, "candidate_panel_sha256": p.json_sha256(panel),
        "authored_witness": [{"step_index": k, "tactic": t, "state_before_text48_sha256": key(name, (k, 0, None)),
                              "state_after_text48_sha256": key(name, (k + 1, 0, None)) if k < depth - 1 else None}
                             for k, t in enumerate(witness)],
        "authored_witness_depth": depth, "authored_witness_tactics": witness,
        "live_initial_endpoint_key": key(name, (0, 0, None)),
        "live_witness_next_tactic_by_endpoint": {key(name, (k, 0, None)): t for k, t in enumerate(witness)},
        "benchmark_start": positions[name][0], "benchmark_end": positions[name][1],
    }
    targets["pilot" if set_name == "pilot" else "formal"].append(p.seal(target))


def run(*args, check=True, env=None):
    started = time.time()
    proc = subprocess.run([sys.executable, *map(str, args)], cwd=PKG, env=env or ENV, capture_output=True, text=True)
    tail = (proc.stdout + proc.stderr).strip().splitlines()
    print(f"$ {Path(str(args[0])).name} {' '.join(map(str, args[1:]))}  [{time.time() - started:.1f}s rc={proc.returncode}]")
    if check and proc.returncode != 0:
        print("\n".join(tail[-40:]))
        raise SystemExit(f"FAILED: {args}")
    return proc


print(run(PKG / "tests/test_exp68_static.py").stdout.splitlines()[-1])

# Exp62 receipts: the fake qualification itself, run once in a scratch folder.
scratch = WORK / "exp62_receipts"
scratch.mkdir()
for stage in ("pilot", "formal"):
    for target in targets[stage]:
        tpath = scratch / f"{target['target_id']}.target.json"
        tpath.write_text(json.dumps(target))
        run(PKG / "experiment68_qualification_worker.py", "--target", tpath, "--output",
            scratch / f"{target['target_id']}.json")
frame = ROOT / "frame"
(frame / "exp62_receipts").mkdir(parents=True)
for target in targets["pilot"] + targets["formal"]:
    receipt = p.read_json(scratch / f"{target['target_id']}.json")
    assert receipt["qualification_gate"] is True, (target["full_name"], receipt.get("error_tail"))
    shutil.copy(scratch / f"{target['target_id']}.json", frame / "exp62_receipts" / f"{target['target_id']}.json")
p.atomic_jsonl_dump(targets["formal"], frame / "targets_formal.jsonl")
p.atomic_jsonl_dump(targets["pilot"], frame / "targets_pilot.jsonl")
p.atomic_json_dump(p.seal({"version": 1, "fake": True,
                           "targets_formal_sha256": p.file_sha256(frame / "targets_formal.jsonl"),
                           "targets_pilot_sha256": p.file_sha256(frame / "targets_pilot.jsonl")}),
                   frame / "receipt.json")

# One formal root differs from its "Exp62" receipt and must be excluded by the requalification.
drift = targets["formal"][-1]
old = p.read_json(frame / "exp62_receipts" / f"{drift['target_id']}.json")
old["root_candidate_rows"][0]["kind"] = "tactic_state"
p.atomic_json_dump(p.seal(old), frame / "exp62_receipts" / f"{drift['target_id']}.json")

out = run(PKG / "requalify_exp68.py", "--workers", "2").stdout
summary = p.read_json(ROOT / "requalification/summary.json")
assert summary["eligible_counts"] == {"pilot": 4, "formal": 15}, summary["eligible_counts"]
assert [e["target_id"] for e in summary["excluded"]] == [drift["target_id"]]
print("requalification excludes the drifted root:", summary["excluded"][0]["differs_from_exp62_in"])

r = run(PKG / "freeze_exp68.py", "--stage", "formal", check=False)
assert r.returncode != 0 and "pilot" in (r.stdout + r.stderr), "formal freeze before the pilot must fail"
run(PKG / "freeze_exp68.py", "--stage", "pilot")
assert run(PKG / "freeze_exp68.py", "--stage", "pilot", check=False).returncode != 0, "refreeze must fail"
run(PKG / "run_exp68.py", "--stage", "pilot")
run(PKG / "recompile_exp68.py", "--stage", "pilot", "--jobs", "3")
pilot = json.loads(run(PKG / "analyze_exp68.py", "--stage", "pilot").stdout)
print("pilot:", json.dumps({k: pilot[k] for k in ("pilot_go", "operational_failure_jobs", "decision_labels")}))
assert pilot["pilot_go"] is True

run(PKG / "freeze_exp68.py", "--stage", "formal")
design = p.read_json(ROOT / "formal/frozen/design.json")
# A claim without a receipt (an interrupted attempt) becomes a failure receipt and is not rerun.
jobs = p.read_jsonl(ROOT / "formal/frozen/jobs.jsonl")
victim = next(j for j in jobs if j["target_id"] == design["root_order"][2] and j["policy"] == "effect_aware")
p.atomic_json_dump({"interrupted": True}, ROOT / "formal/execution/claims" / f"{victim['job_id']}.json")
# One root fails to open in the policy runs (an operational failure of every policy).
env_fail = dict(ENV, FAKE_FAIL_THEOREM="t08")
proc = subprocess.run(["bash", str(PKG / "run_exp68_server_safe.sh"), "formal", "3"], cwd=PKG, env=env_fail,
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
assert "EXP68-formal-DONE" in log, log[-3000:]
print([line for line in log.splitlines() if "END" in line or "DONE" in line])
formal = json.loads(run(PKG / "analyze_exp68.py", "--stage", "formal", "--full").stdout)
audit = json.loads(run(PKG / "audit_exp68.py", "--stage", "formal").stdout)
print("audit:", audit["audit_passed"], audit["checks"], audit["recompilation_problems"])
assert audit["audit_passed"] is True
export = json.loads(run(PKG / "export_exp68.py").stdout)
print("export:", export)
assert run(PKG / "export_exp68.py", check=False).returncode != 0, "export overwrite must fail"

# Summaries the test checks.
rr = formal["random_representative_vs_effect_aware"]
rec = formal["recompilation"]
print(json.dumps({
    "decisions": formal["decision_labels"], "search_level": formal["search_level_decision_labels"],
    "integrity": formal["integrity_checks"], "failures": formal["operational_failure_jobs"],
    "effect_aware_verified": {k: formal["decisions"]["effect_aware"]["verified"]["coverage"][k]
                              for k in ("losses", "gains", "incomplete_pairs_counted_as_losses",
                                        "full_multistep_solves")},
    "global_merge_verified_losses": formal["decisions"]["global_merge"]["verified"]["coverage"]["losses"],
    "efficiency": {k: formal["decisions"][k]["efficiency"]["paired_mean_full_minus_policy_tactic_invocations"]
                   for k in p.PRUNING_POLICIES},
    "rr": {k: rr[k] for k in ("informative_roots", "informative_roots_with_distinct_printed_state",
                              "differing_roots", "differences_without_a_different_choice")},
    "recompilation": {"controls": rec["controls"], "controls_recompiled": rec["controls_recompiled"],
                      "per_policy": rec["per_policy"], "failures": rec["failures"]},
    "reproduction": formal["reproduction_of_exp62"]["comparisons"],
    "by_set": {s: v["roots"] for s, v in formal["by_set"].items()},
}, indent=1))
paired = p.read_jsonl(ROOT / "formal/analysis/paired_root_metrics.jsonl")
by_name = {r["theorem_id"].split("::")[1]: r for r in paired}
assert by_name["t06"]["control_verified"] is False and by_name["t06"]["effect_aware_verified_loss"] is True
assert by_name["t08"]["full_operational_failure"] is True and by_name["t08"]["global_merge_verified_loss"] is True
victim_row = next(r for r in paired if r["target_id"] == victim["target_id"])
assert victim_row["effect_aware_operational_failure"] is True and victim_row["effect_aware_verified_loss"] is True
victim_receipt = p.read_json(ROOT / "formal/execution/jobs" / f"{victim['job_id']}.json")
assert victim_receipt["stop_reason"] == "prior_attempt_interrupted_without_receipt"
print("FAKE PIPELINE CHECKS PASSED")

# In-process checks of the descriptive parts the fake rarely produces.
import zipfile  # noqa: E402
import analyze_exp68 as an  # noqa: E402
data = an.load(ROOT, "formal")
tid = design["root_order"][0]
data["by_root"][tid]["random_representative"]["tactic_invocations"] += 5
data["by_root"][tid]["random_representative"]["representative_not_first"] = 2
summ = an.representative_summary(an.representative_rows(data, an.paired_rows(data)))
assert summ["differing_roots"] == 1 and summ["differing_root_list"][0]["target_id"] == tid, summ
data = an.load(ROOT, "formal")
fake62 = WORK / "fake62.zip"
with zipfile.ZipFile(fake62, "w") as z:
    lines = []
    for target_id in design["root_order"]:
        if data["targets"][target_id]["phase"] != "confirmation":
            continue
        for policy in p.EXP62_POLICIES:
            row = dict(data["by_root"][target_id][policy])
            job_id = p.json_sha256(["62", target_id, policy])[:24]
            lines.append(json.dumps({"target_id": target_id, "policy": policy, "job_id": job_id}))
            if target_id == tid and policy == "full":
                row["tactic_invocations"] = int(row["tactic_invocations"]) + 1
            row.pop("record_sha256", None)
            z.writestr(f"{p.EXP62['prefix']}confirmation/execution/jobs/{job_id}.json", json.dumps(p.seal(row)))
    z.writestr(f"{p.EXP62['prefix']}confirmation/frozen/jobs.jsonl", "\n".join(lines) + "\n")
repro, rows = an.reproduction(data, fake62)
print("reproduction on a synthetic archive:", {k: repro[k] for k in ("comparisons", "all_fields_agree", "differing")})
assert repro["comparisons"] == 4 * sum(data["targets"][t]["phase"] == "confirmation" for t in design["root_order"])
assert repro["differing"] == [{"target_id": tid, "policy": "full", "fields": ["tactic_invocations"]}]

# The audit catches a recompilation verdict that does not follow from the stored Lean output.
units = sorted((ROOT / "formal/recompile/units").glob("*.json"))
target_unit = units[0]
backup = target_unit.read_bytes()
value = p.read_json(target_unit)
value["verified"] = not value["verified"]
value.pop("record_sha256")
p.atomic_json_dump(p.seal(value), target_unit)
bad = json.loads(run(PKG / "audit_exp68.py", "--stage", "formal", check=False).stdout)
print("tampered audit:", bad["audit_passed"], bad["recompilation_problems"])
assert bad["audit_passed"] is False
target_unit.write_bytes(backup)
assert json.loads(run(PKG / "audit_exp68.py", "--stage", "formal").stdout)["audit_passed"] is True
print("FAKE IN-PROCESS CHECKS PASSED")
