"""End-to-end test of the Exp70 package with a fake LeanDojo and a fake lake. No Lean is run.

In a fresh folder it builds 20 synthetic theorems, a synthetic "Exp68 results
archive" for them (its three text policies are searched here by a separate
small implementation of the Exp68 loop) and a stand-in for the REPL build.
Then it runs every step of the package on a copy of it: the frame, the pilot
and its gate, the formal stage through run_exp70_server_safe.sh (with one
interrupted claim and one theorem that fails to open), recompilation (one
control and the proofs ending in aesop fail), analysis, audit (also after
tampering) and export. Takes well under a minute.

In the copy, two constants of experiment70_protocol.py are replaced: the
SHA-256 of the Exp68 archive and the expected number of roots. The package
itself has no switch that bypasses a check.

The fake states are built so that the printed text hides a detail that
decides the behaviour, while text and structure together never do (see
lib/fakesem.py). Pruning by the both key among siblings therefore loses
nothing in this test, and pruning by the text key can.

Usage: python3 tests/fake_pipeline/harness.py [--work NEW_DIR]
"""
import argparse
import collections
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
    WORK = Path(tempfile.mkdtemp(prefix="exp70_fake_"))
print(f"work folder {WORK}")
MZX = WORK / "mzx"
ROOT = MZX / "artifacts/v70/structure_key_search"
REPO = WORK / "mathlib4"
(MZX / "exports").mkdir(parents=True)
(REPO / ".git").mkdir(parents=True)
(REPO / "lean-toolchain").write_text("leanprover/lean4:v4.10.0-rc1\n")
shutil.copytree(ORIGINAL, MZX / ORIGINAL.name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
PKG = MZX / ORIGINAL.name
FAKE = PKG / "tests/fake_pipeline"
FORMAL_ROOTS = 16


def replace_once(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        raise SystemExit(f"{path.name}: expected exactly one {old!r}")
    path.write_text(text.replace(old, new), encoding="utf-8")


replace_once(PKG / "experiment70_protocol.py", 'EXPECTED_ROOTS = {"pilot": 4, "formal": 93}',
             f'EXPECTED_ROOTS = {{"pilot": 4, "formal": {FORMAL_ROOTS}}}')

ENV = dict(os.environ, PYTHONPATH=str(FAKE / "lib"), PATH=f"{FAKE / 'bin'}:{os.environ['PATH']}",
           MZX_ROOT=str(MZX), EXP70_ROOT=str(ROOT), EXP70_MATHLIB_REPO=str(REPO),
           FAKE_DOJO_SPEC=str(WORK / "spec.json"), PYTHONDONTWRITEBYTECODE="1")
ENV.pop("LEAN_PATH", None)
sys.path.insert(0, str(PKG))
os.environ.update(ENV)
os.environ.pop("LEAN_PATH", None)
import experiment70_protocol as p  # noqa: E402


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
print(run(ORIGINAL / "tests/test_exp70_static.py", cwd=ORIGINAL).stdout.splitlines()[-1])

# ---- synthetic theorems -------------------------------------------------------------------
GENERIC = ["trivial", "simp_all", "simp", "aesop", "rfl", "norm_num", "omega", "linarith"]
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
    if last_aesop:
        witness[-1] = "aesop"
    spec[name] = {"witness": witness, "aesop_finishes": aesop_finishes, "structure_fails": name == "t05"}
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
    return p.text_key(fakesem.text(name, state))


targets = {"pilot": [], "formal": []}
for name, set_name, stratum, depth, _, _ in PLAN:
    witness = spec[name]["witness"]
    panel = GENERIC + [t for t in witness if t not in GENERIC]
    targets["pilot" if set_name == "pilot" else "formal"].append(p.seal({
        "target_id": p.json_sha256(["fake", name])[:24], "theorem_id": f"Fake/Basic.lean::{name}",
        "file_path": "Fake/Basic.lean", "full_name": name, "set": set_name, "stratum": stratum,
        "repo_commit": p.REPO_COMMIT, "candidate_panel": panel, "candidate_panel_sha256": p.json_sha256(panel),
        "authored_witness_depth": depth, "authored_witness_tactics": witness,
        "live_initial_endpoint_key": key(name, (0, 0, None, 0)),
        "live_witness_next_tactic_by_endpoint": {key(name, (k, 0, None, 0)): t for k, t in enumerate(witness)},
        "benchmark_start": positions[name][0], "benchmark_end": positions[name][1],
    }))


# ---- the "Exp68" receipts: the Exp68 search loop, written again here ---------------------
def exp68_search(target, policy):
    name = target["full_name"]
    start = fakesem.INITIAL
    queue = collections.deque([(start, [], frozenset({key(name, start)}))])
    observed, kept = {key(name, start)}, {key(name, start)}
    rows, expanded, calls, timeouts, proof, reason = [], 0, 0, 0, None, "queue_exhausted"
    while queue:
        if expanded >= p.MAX_EXPANDED_NODES:
            reason = "maximum_expanded_nodes"
            break
        state, path, ancestors = queue.popleft()
        if len(path) >= p.MAX_SEARCH_DEPTH:
            continue
        expanded += 1
        here = key(name, state)
        candidates = list(target["candidate_panel"])
        witness = target["live_witness_next_tactic_by_endpoint"].get(here)
        if witness in candidates:
            candidates.remove(witness)
            candidates.insert(3, witness)
        children, stop = [], False
        for tactic in candidates:
            if calls >= p.MAX_TACTIC_INVOCATIONS:
                reason, stop = "maximum_tactic_invocations", True
                break
            calls += 1
            result = fakesem.step(name, state, tactic)
            row = {"expanded_node_ordinal": expanded, "parent_endpoint_key": here, "tactic": tactic,
                   "terminal": result[0] == "proved", "endpoint_key": None,
                   "kind": {"proved": "proof_finished", "state": "tactic_state", "timeout": "tactic_timeout",
                            "error": "lean_rejection"}[result[0]]}
            rows.append(row)
            if result[0] == "proved":
                proof, reason, stop = path + [tactic], "proved", True
                break
            if result[0] == "state":
                row["endpoint_key"] = key(name, result[1])
                observed.add(row["endpoint_key"])
                children.append((tactic, result[1], row["endpoint_key"]))
            timeouts += result[0] == "timeout"
        if stop:
            break
        seen = set() if policy == "effect_aware" else set(kept)
        for tactic, state_after, child_key in children:
            if policy != "full":
                if child_key in seen:
                    continue
                seen.add(child_key)
            if child_key in ancestors:
                continue
            queue.append((state_after, path + [tactic], ancestors | {child_key}))
            kept.add(child_key)
    return {"target_id": target["target_id"], "policy": policy, "solved": proof is not None, "proof": proof,
            "tactic_invocations": calls, "expanded_nodes": expanded, "stop_reason": reason, "tactic_timeouts": timeouts,
            "transition_rows": rows, "unique_observed_endpoint_keys": sorted(observed)}


def write_exp68_archive(path, change=None):
    """A stand-in for the Exp68 results archive; ``change`` edits one receipt before it is sealed."""
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for stage in ("pilot", "formal"):
            prefix = f"{p.EXP68['prefix']}{stage}/"
            raw = "".join(json.dumps(t, ensure_ascii=False, sort_keys=True) + "\n" for t in targets[stage]).encode()
            jobs = []
            for target in targets[stage]:
                for policy in ("full", "effect_aware", "global_merge"):
                    job_id = p.json_sha256(["68", stage, target["target_id"], policy])[:24]
                    jobs.append({"target_id": target["target_id"], "policy": policy, "job_id": job_id})
                    receipt = dict(exp68_search(target, policy), job_id=job_id)
                    if change is not None:
                        change(stage, target, policy, receipt)
                    z.writestr(f"{prefix}execution/jobs/{job_id}.json", json.dumps(p.seal(receipt)))
            z.writestr(prefix + "frozen/targets.jsonl", raw)
            z.writestr(prefix + "frozen/jobs.jsonl", "".join(json.dumps(j) + "\n" for j in jobs))
            z.writestr(prefix + "frozen/design.json", json.dumps(p.seal({
                "protocol_version": p.EXP68["protocol_version"], "stage": stage, "roots": len(targets[stage]),
                "targets_sha256": hashlib.sha256(raw).hexdigest(),
                "root_order": [t["target_id"] for t in targets[stage]],
                "budgets": {"maximum_expanded_nodes": p.MAX_EXPANDED_NODES, "maximum_search_depth": p.MAX_SEARCH_DEPTH,
                            "maximum_tactic_invocations": p.MAX_TACTIC_INVOCATIONS}})))


ARCHIVE = MZX / "exports" / p.EXP68["results_name"]
write_exp68_archive(ARCHIVE)
REAL_SHA = p.EXP68["results_sha256"]
replace_once(PKG / "experiment70_protocol.py", REAL_SHA, p.file_sha256(ARCHIVE))
p.EXP68["results_sha256"] = p.file_sha256(ARCHIVE)

# ---- a stand-in for the REPL build (the real build needs Lean; build_exp70_repl.py tests it) ----
paths = p.repl_paths(ROOT)
for folder in (paths["src"], paths["lib"]):
    folder.mkdir(parents=True)
shutil.copyfile(PKG / "lean/Exp70Structure.lean", paths["src"] / "Exp70Structure.lean")
(paths["src"] / "Exp70Repl.lean").write_text("-- stand-in of the fake pipeline\n")
for module in ("Exp70Structure", "Exp70Repl"):
    (paths["lib"] / f"{module}.olean").write_bytes(f"fake olean of {module}\n".encode())
names = ("src/Exp70Structure.lean", "src/Exp70Repl.lean", "lib/Exp70Structure.olean", "lib/Exp70Repl.olean")
p.atomic_json_dump(p.seal({
    "schema": p.REPL_SCHEMA, "version": p.VERSION, "protocol_version": p.PROTOCOL_VERSION, "fake": True,
    "mathlib_repo": str(REPO),
    "lean_version": "Lean (version 4.10.0-rc1, x86_64-unknown-linux-gnu, commit fake, Release)",
    "original_repl_sha256": "0" * 64, "original_repl_is_reference": False, "reference_repl_sha256": "0" * 64,
    "patch_lines": {"removed": 0, "added": 0},
    "package_structure_source_sha256": p.file_sha256(PKG / "lean/Exp70Structure.lean"),
    "files": [{"path": n, "bytes": (paths["base"] / n).stat().st_size, "sha256": p.file_sha256(paths["base"] / n)}
              for n in names],
    "selftests": {}, "selftests_passed": True}), paths["receipt"])
assert json.loads(run(PKG / "build_exp70_repl.py").stdout)["already_built"] is True

# ---- frame and pilot --------------------------------------------------------------------
frame = json.loads(run(PKG / "build_exp70_frame.py").stdout)
assert frame["pilot"]["roots"] == 4 and frame["formal"]["roots"] == FORMAL_ROOTS, frame
assert run(PKG / "build_exp70_frame.py", check=False).returncode != 0, "the frame must not be overwritten"
r = run(PKG / "freeze_exp70.py", "--stage", "formal", check=False)
assert r.returncode != 0 and "pilot" in (r.stdout + r.stderr), "formal freeze before the pilot must fail"
olean = paths["lib"] / "Exp70Repl.olean"
saved = olean.read_bytes()
olean.write_bytes(b"changed\n")
assert run(PKG / "freeze_exp70.py", "--stage", "pilot", check=False).returncode != 0, "a changed REPL must stop the freeze"
olean.write_bytes(saved)
run(PKG / "freeze_exp70.py", "--stage", "pilot")
assert run(PKG / "freeze_exp70.py", "--stage", "pilot", check=False).returncode != 0, "refreeze must fail"
olean.write_bytes(b"changed\n")
assert run(PKG / "run_exp70.py", "--stage", "pilot", check=False).returncode != 0, "a changed REPL must stop the run"
olean.write_bytes(saved)
assert not (ROOT / "pilot/execution").exists(), "no job may start with a changed REPL"
run(PKG / "run_exp70.py", "--stage", "pilot")
run(PKG / "recompile_exp70.py", "--stage", "pilot", "--jobs", "3")
pilot = json.loads(run(PKG / "analyze_exp70.py", "--stage", "pilot").stdout)
print("pilot:", json.dumps({k: pilot[k] for k in ("pilot_go", "operational_failure_jobs", "struct_key_unavailable",
                                                 "reproduction_of_exp68")}))
assert pilot["pilot_go"] is True
assert pilot["reproduction_of_exp68"]["all_fields_agree"] == pilot["reproduction_of_exp68"]["comparisons"] == 12
assert json.loads(run(PKG / "audit_exp70.py", "--stage", "pilot").stdout)["audit_passed"] is True

# ---- formal stage ------------------------------------------------------------------------
run(PKG / "freeze_exp70.py", "--stage", "formal")
design = p.read_json(ROOT / "formal/frozen/design.json")
# A claim without a receipt (an interrupted attempt) becomes a failure receipt and is not rerun.
jobs = p.read_jsonl(ROOT / "formal/frozen/jobs.jsonl")
victim = next(j for j in jobs if j["target_id"] == design["root_order"][2] and j["policy"] == "sibling_text")
p.atomic_json_dump({"interrupted": True}, ROOT / "formal/execution/claims" / f"{victim['job_id']}.json")
# One root fails to open in the policy runs (an operational failure of every policy).
env_fail = dict(ENV, FAKE_FAIL_THEOREM="t08")
proc = subprocess.run(["bash", str(PKG / "run_exp70_server_safe.sh"), "formal", "3"], cwd=PKG, env=env_fail,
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
assert "EXP70-formal-DONE" in log, log[-3000:]
print([line for line in log.splitlines() if "END" in line or "DONE" in line])
formal = json.loads(run(PKG / "analyze_exp70.py", "--stage", "formal", "--full").stdout)
audit = json.loads(run(PKG / "audit_exp70.py", "--stage", "formal").stdout)
print("audit:", audit["audit_passed"], audit["checks"], audit["replay_problems"], audit["recompilation_problems"])
assert audit["audit_passed"] is True and audit["searches_replayed"] == 6 * FORMAL_ROOTS - 7
export = json.loads(run(PKG / "export_exp70.py").stdout)
print("export:", export)
assert run(PKG / "export_exp70.py", check=False).returncode != 0, "export overwrite must fail"

# Summaries the test checks.
dec, rec, repro = formal["decisions"], formal["recompilation"], formal["reproduction_of_exp68"]
print(json.dumps({
    "decisions": formal["decision_labels"], "search_level": formal["search_level_decision_labels"],
    "integrity": formal["integrity_checks"], "failures": formal["operational_failure_jobs"],
    "struct_key_unavailable": formal["struct_key_unavailable"],
    "against_full": {name: {"verified_losses": dec[name]["verified"]["coverage"]["losses"],
                            "search_losses": dec[name]["search"]["coverage"]["losses"],
                            "gains": dec[name]["verified"]["coverage"]["gains"],
                            "mean_saving": dec[name]["efficiency"]["paired_mean_full_minus_policy_tactic_invocations"]}
                     for name in p.PRUNING_POLICIES},
    "key_comparisons": {name: {k: v for k, v in value.items() if k != "differing_roots"}
                        for name, value in formal["key_comparisons"].items()},
    "duplicate_statistics": formal["duplicate_statistics"],
    "recompilation": {"controls": rec["controls"], "controls_recompiled": rec["controls_recompiled"],
                      "per_policy": rec["per_policy"], "failures": rec["failures"]},
    "reproduction": {k: repro[k] for k in ("comparisons", "all_fields_agree", "timing_confounded_comparisons",
                                           "comparisons_without_timeouts_all_fields_agree", "differing")},
    "by_set": {s: v["roots"] for s, v in formal["by_set"].items()},
}, indent=1))
paired = p.read_jsonl(ROOT / "formal/analysis/paired_root_metrics.jsonl")
by_name = {r["theorem_id"].split("::")[1]: r for r in paired}
assert all(formal["integrity_checks"].values())
assert by_name["t06"]["control_verified"] is False and by_name["t06"]["sibling_both_verified_loss"] is True
assert by_name["t08"]["full_operational_failure"] is True and by_name["t08"]["global_both_verified_loss"] is True
victim_row = next(r for r in paired if r["target_id"] == victim["target_id"])
assert victim_row["sibling_text_operational_failure"] is True and victim_row["sibling_text_verified_loss"] is True
victim_receipt = p.read_json(ROOT / "formal/execution/jobs" / f"{victim['job_id']}.json")
assert victim_receipt["stop_reason"] == "prior_attempt_interrupted_without_receipt"
assert formal["operational_failure_jobs"] == 7
# Siblings equal in text and structure behave alike in this fake, so the both key loses nothing:
# only the root that failed to open (and, after recompilation, the root whose control fails).
assert dec["sibling_both"]["search"]["coverage"]["losses"] == 1, dec["sibling_both"]["search"]["coverage"]
assert dec["sibling_both"]["verified"]["coverage"]["losses"] == 2, dec["sibling_both"]["verified"]["coverage"]
assert dec["sibling_both"]["verified"]["coverage"]["loss_roots"] == [
    t["target_id"] for t in targets["formal"] if t["full_name"] in ("t06", "t08")]
cmp_sibling = formal["key_comparisons"]["sibling_both_vs_sibling_text"]
assert cmp_sibling["children_dropped_by_text_with_other_structure"] > 0, "the fake must hide structure behind text"
assert cmp_sibling["roots_differing_in_tactic_invocations"] > 0
assert formal["duplicate_statistics"]["text_groups_split_by_structure"] > 0
assert formal["duplicate_statistics"]["structure_groups_split_by_text"] > 0
assert formal["duplicate_statistics"]["sibling_duplicates_both"] <= min(
    formal["duplicate_statistics"]["sibling_duplicates_text"], formal["duplicate_statistics"]["sibling_duplicates_struct"])
assert formal["struct_key_unavailable"] > 0, "one fake theorem must have states without a structure key"
# The three text policies repeat the "Exp68" receipts, except at the root that failed and the interrupted job.
assert repro["comparisons"] == 3 * FORMAL_ROOTS and repro["all_fields_agree"] == repro["comparisons"] - 4
assert sorted((d["target_id"], d["policy"]) for d in repro["differing"]) == sorted(
    [(victim["target_id"], "sibling_text")] + [(next(t["target_id"] for t in targets["formal"] if t["full_name"] == "t08"),
                                                 pol) for pol in ("full", "sibling_text", "global_text")])
print("FAKE PIPELINE CHECKS PASSED")

# ---- in-process checks -------------------------------------------------------------------
import analyze_exp70 as an  # noqa: E402

# The reproduction table reports a receipt that differs from its Exp68 receipt.
data = an.load(ROOT, "formal")
tid = design["root_order"][0]
changed = WORK / "changed68.zip"


def one_more_call(stage, target, policy, receipt):
    if stage == "formal" and target["target_id"] == tid and policy == "global_merge":
        receipt["tactic_invocations"] += 1


write_exp68_archive(changed, one_more_call)
repro2, _ = an.reproduction(data, changed)
print("reproduction against a changed archive:", repro2["differing"][:1], "…")
assert {"target_id": tid, "policy": "global_text", "timing_confounded": an.timing_confounded(
    data["by_root"][tid]["global_text"]), "fields": ["tactic_invocations"]} in repro2["differing"]
assert repro2["all_fields_agree"] == repro["all_fields_agree"] - 1


def audit_fails_with(path, edit, expect):
    """Edit one sealed receipt, expect the audit to fail in ``expect``, restore it."""
    backup = path.read_bytes()
    value = p.read_json(path)
    edit(value)
    value.pop("record_sha256", None)
    p.atomic_json_dump(p.seal(value), path)
    bad = json.loads(run(PKG / "audit_exp70.py", "--stage", "formal", check=False).stdout)
    path.write_bytes(backup)
    assert bad["audit_passed"] is False and bad["checks"][expect] is False, (expect, bad["checks"])
    return bad


# A recompilation verdict that does not follow from the stored Lean output.
unit_path = sorted((ROOT / "formal/recompile/units").glob("*.json"))[0]
bad = audit_fails_with(unit_path, lambda v: v.update(verified=not v["verified"]), "recompilations_consistent")
print("tampered verdict:", bad["recompilation_problems"])

# A search that did not keep the children its policy keeps: the receipt of full under the name of sibling_text.
replays = [(t, data["by_root"][t]) for t in design["root_order"]]
rows2 = next(rows for _, rows in replays if rows["full"].get("sibling_duplicates_text", 0) > 0
             and rows["sibling_text"].get("operational_failure") is not True)
full_row, text_row = rows2["full"], rows2["sibling_text"]


def relabel(value):
    kept = {k: value[k] for k in ("job", "job_id", "policy", "pruning_key", "input_identity_sha256")}
    value.clear()
    value.update(full_row)
    value.update(kept)


bad = audit_fails_with(ROOT / "formal/execution/jobs" / f"{text_row['job_id']}.json", relabel,
                       "searches_replayed_as_their_policy")
print("relabelled search:", next(iter(bad["replay_problems"].values()))[:2])

# A structure key changed in one executed tactic.
key_row = next(rows["sibling_both"] for _, rows in replays if any(
    t.get("struct_key") for t in rows["sibling_both"].get("transition_rows") or []))


def other_key(value):
    row = next(t for t in value["transition_rows"] if t.get("struct_key"))
    row["struct_key"] = p.STRUCTURE_KEY_PREFIX + "0" * 32


bad = audit_fails_with(ROOT / "formal/execution/jobs" / f"{key_row['job_id']}.json", other_key,
                       "searches_replayed_as_their_policy")
print("changed structure key:", next(iter(bad["replay_problems"].values()))[:1])
assert json.loads(run(PKG / "audit_exp70.py", "--stage", "formal").stdout)["audit_passed"] is True
print("FAKE IN-PROCESS CHECKS PASSED")
