"""Test of run_exp73_chain.sh on the fake pipeline, without Lean and without a GPU.

The harness is run first; its fake repositories and archives are then given to a fresh copy of
the package, and the chain runs from the checks to the export with fakepy.py as its Python.
The test checks that the chain ends with EXP73-CHAIN-DONE, takes the formal stage through the
pilot gate and the rule for 16 or 24 theorems per repository, and writes the export. A second
start must skip every step that is done and end the same way. On a second root, a generator
that fails must stop the chain after two passes, before any Lean step of the pilot. Takes a
few minutes.

Usage: python3 tests/fake_pipeline/chain_test.py [--work NEW_DIR]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ORIGINAL = Path(__file__).resolve().parents[2]
parser = argparse.ArgumentParser()
parser.add_argument("--work", help="a folder that does not exist yet (default: a new temporary folder)")
cli = parser.parse_args()
WORK = Path(cli.work).resolve() if cli.work else Path(tempfile.mkdtemp(prefix="exp73_chain_"))
WORK.mkdir(parents=True, exist_ok=True)
print(f"work folder {WORK}", flush=True)


def check(condition: bool, label: str) -> None:
    if not condition:
        raise AssertionError(label)
    print(f"ok  {label}", flush=True)


# The harness makes the fake repositories and archives (and checks the package on its own).
fake = WORK / "harness"
subprocess.run([sys.executable, str(ORIGINAL / "tests/fake_pipeline/harness.py"), "--work", str(fake)], check=True,
               stdout=subprocess.DEVNULL)

MZX = WORK / "mzx"
PKG = MZX / ORIGINAL.name
ROOT = MZX / "artifacts/v73/strict_key_new_states"
shutil.copytree(ORIGINAL, PKG, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
sys.path.insert(0, str(PKG))
sys.dont_write_bytecode = True
import experiment73_protocol as p  # noqa: E402
import generate_exp73  # noqa: E402

(MZX / "exports").mkdir(parents=True)
hashes = {"archives": {}}
for key, spec in p.ARCHIVES.items():
    target = MZX / "exports" / spec["name"]
    source = fake / f"{key}.zip"
    if source.is_file():
        shutil.copyfile(source, target)
    else:  # Exp65's first archive is read only by the checkout verification, which the fake replaces
        with zipfile.ZipFile(target, "w") as z:
            z.writestr("placeholder.txt", "fake\n")
    hashes["archives"][key] = p.file_sha256(target)
model = MZX / "models" / p.GENERATION_MODEL
model.mkdir(parents=True)
(model / "config.json").write_text("{}\n", encoding="utf-8")
hashes["model"] = generate_exp73.model_files(model)["files_sha256"]

mapping = json.loads((fake / "mzx/artifacts/v73/strict_key_new_states/environment/checkout_map.json")
                     .read_text(encoding="utf-8"))["repositories"]
p.atomic_json_dump({"repositories": mapping}, ROOT / "environment/checkout_map.json")
p.atomic_json_dump(p.seal({"checkout_map_sha256": p.file_sha256(ROOT / "environment/checkout_map.json"),
                           "repositories_verified": len(mapping), "verification_complete": True, "fake": True}),
                   ROOT / "environment/preparation.json")

fakepy = PKG / "tests/fake_pipeline/fakepy.py"
fakepy.chmod(0o755)
(PKG / "tests/fake_pipeline/bin/lake").chmod(0o755)
env = dict(os.environ, PATH=os.pathsep.join([str(PKG / "tests/fake_pipeline/bin"), os.environ["PATH"]]),
           MZX_ROOT=str(MZX), EXP73_ROOT=str(ROOT), EXP73_MODELS=str(MZX / "models"), EXP73_PYTHON=str(fakepy),
           EXP73_GENERATOR_PYTHON=str(fakepy), EXP73_JOBS="4", EXP73_SKIP_GPU_CHECK="1",
           FAKE_EXP73_HASHES=json.dumps(hashes), PYTHONDONTWRITEBYTECODE="1")


def chain(name: str, **changes: str) -> tuple[int, str]:
    out = WORK / f"{name}.out"
    with out.open("w", encoding="utf-8") as handle:
        code = subprocess.run(["bash", str(PKG / "run_exp73_chain.sh")], env=dict(env, **changes), cwd=str(MZX),
                              stdout=handle, stderr=subprocess.STDOUT).returncode
    text = out.read_text(encoding="utf-8")
    return code, text


code, text = chain("chain1")
last = text.strip().splitlines()[-1]
check(code == 0 and "EXP73-CHAIN-DONE" in last, f"the chain runs to the export ({last[:160]})")
decision = re.search(r"projected states with strict pairs at 16 per repository: (\S+) \(minimum (\S+)\); "
                     r"formal stage takes (\d+)", text)
check(decision is not None and int(decision.group(3)) == (16 if float(decision.group(1)) >= float(decision.group(2))
                                                          else 24),
      f"the formal stage follows the rule for 16 or 24 theorems ({decision.group(0) if decision else None})")
receipt = p.read_json(ROOT / "frame/formal/receipt.json")
check(receipt["starts_per_repository"] == int(decision.group(3)), "the formal roots use that number")
summary = p.read_json(ROOT / "qualification/summary.json")
check(summary["starts_per_repository"] >= int(decision.group(3)), "the qualification reached that number first")
check(p.read_json(ROOT / "analysis/pilot/summary.json")["pilot_go"] is True
      and p.read_json(ROOT / "audit/audit.json")["audit_passed"] is True, "the pilot gate and the audit passed")
export = MZX / "exports/experiment73_strict_key_new_states_results.zip"
check(export.is_file() and (MZX / "exports" / (export.name + ".sha256")).is_file(), "the export and its SHA-256 exist")
for label in ("measure pilot", "run pilot", "measure formal", "run formal", "confirm formal", "follow-up push2"):
    check(f"DONE {label}" in text, f"step done: {label}")

before = p.file_sha256(export)
code, text = chain("chain2")
last = text.strip().splitlines()[-1]
lean_steps = [line for line in text.splitlines() if "START" in line and any(
    w in line for w in ("measure", "run pilot", "run formal", "confirm", "follow-up", "generate", "qualify", "freeze",
                        "pairs", "roots", "audit", "export"))]
check(code == 0 and "EXP73-CHAIN-DONE" in last and not lean_steps and p.file_sha256(export) == before,
      f"started again, the chain skips every finished step ({lean_steps[:3]})")

second = MZX / "artifacts/v73/second_root"
shutil.copytree(ROOT / "environment", second / "environment")
code, text = chain("chain3", EXP73_ROOT=str(second), EXP73_GENERATOR_PYTHON="/bin/false")
last = text.strip().splitlines()[-1]
check(code != 0 and "EXP73-CHAIN-STOP generate pilot roots is not complete after two passes" in last
      and "(pass 2)" in text and not (second / "measure").exists(),
      f"a failing generator stops the chain before the pilot measurement ({last[22:110]})")
print("EXP73 CHAIN TEST PASSED", flush=True)
