"""Static tests of the Exp74 package. No Lean and no GPU are needed.

They check the package files, the constants that must equal those of Exp67,
the candidate rule against the audit's own statement of it, the per-width
measures against the audit's own count, and the generation and candidate
steps end to end on a synthetic pilot with a stand-in for the model, and the
analysis and the audit on synthetic rows, including two tampered copies.

Correction fix1. The synthetic first root is frozen with the locks of the
first package and holds rows of a failed Lean process (without
initial_endpoint), in Exp74 and in the Exp67 archive. The fix1 root is made
from it, and the analysis, the audit and the export run on the fix1 root. The
lock checks must refuse a first root frozen with other execution code, and the
audit must fail when a copied file changes.
Run: python3 tests/test_exp74_static.py
"""
from __future__ import annotations

import argparse
import hashlib
import json
import py_compile
import random
import sys
import tempfile
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGE))

import experiment74_fix1 as fx  # noqa: E402
import experiment74_protocol as p  # noqa: E402


def check(condition: bool, label: str) -> None:
    if not condition:
        raise AssertionError(label)
    print(f"ok  {label}")


def test_files() -> None:
    for name in fx.FIX1_PACKAGE_FILES:
        path = PACKAGE / name
        check(path.is_file(), f"package file present: {name}")
        if name.endswith(".py"):
            with tempfile.TemporaryDirectory() as tmp:
                py_compile.compile(str(path), cfile=str(Path(tmp) / "x.pyc"), doraise=True)
    listed = set(fx.FIX1_PACKAGE_FILES) | {"PACKAGE_MANIFEST.json"}
    present = {str(x.relative_to(PACKAGE)) for x in PACKAGE.rglob("*") if x.is_file()
               and "__pycache__" not in x.parts and x.suffix != ".pyc"}
    check(present <= listed, f"no unlisted file in the package: {sorted(present - listed)}")
    manifest = PACKAGE / "PACKAGE_MANIFEST.json"
    if manifest.is_file():
        rows = json.loads(manifest.read_text(encoding="utf-8"))["files"]
        check({r["path"] for r in rows} == set(fx.FIX1_PACKAGE_FILES)
              and all(p.file_sha256(PACKAGE / r["path"]) == r["sha256"] for r in rows),
              "every package file has the SHA-256 of the manifest")
    unchanged = [n for n in p.PACKAGE_FILES if n not in fx.CHANGED_FILES]
    check(set(fx.CHANGED_FILES) <= set(p.PACKAGE_FILES) and "experiment74_worker.py" in unchanged
          and "run_exp74.py" in unchanged and "experiment74_protocol.py" in unchanged,
          "fix1 changes only the analysis, the audit, the export, this test and the README")
    check(all(fx.CHANGED_FILES[n] != p.file_sha256(PACKAGE / n) for n in fx.CHANGED_FILES),
          "every changed file differs from its frozen version")


def test_constants() -> None:
    check(p.file_sha256(PACKAGE / "Experiment65StrictWorker.lean") == p.EXP65_LEAN_WORKER_SHA256
          == "0412ad1a87c8cf5a3ef5fd7936e866fab3a82b089e1ecdb7b0baf65592e67c76",
          "the measurement program is version 2, the one Exp67 used")
    check(p.MODEL_SPEC["files_sha256"] == "b1f743af55edf2655c9d345c413b5efa0d8f86e5d9dbbc0607788d0847d430d2"
          and p.MODEL_SPEC["max_input_tokens"] == 2300 and p.MODEL_SPEC["max_new_tokens"] == 512,
          "the model files and limits of Exp67")
    check(p.WIDTHS == (2, 4, 8, 16, 32, 64) and p.PRIMARY_WIDTH == 64 and p.BEAM["do_sample"] is False
          and p.BEAM["length_penalty"] == 0.0, "six beam widths, no sampling, length penalty 0")
    check(p.EXP67_RESULTS["sha256"] == "fc117474145ff99c2a47f5f603a879cc43691c2a55356f3379d4b16ece563550",
          "the Exp67 results archive")


def synthetic_widths(rng: random.Random) -> dict[str, dict]:
    vocab = ["simp", "simp ", " simp", "rfl", "ring", "ring_nf", "linarith", "omega", "exact h", "exact  h",
             "", "#eval 1", "simp [foo]", "norm_num", "aesop", "intro x"]
    return {str(w): {"texts": [rng.choice(vocab) for _ in range(w)], "scores": [-float(i) for i in range(w)]}
            for w in p.WIDTHS}


def test_candidates() -> None:
    import audit_exp74 as audit
    rng = random.Random(7)
    for _ in range(200):
        widths = synthetic_widths(rng)
        mine, excluded = p.build_beam_candidates(widths)
        own = audit.own_candidates(widths)
        assert [(c["text"], c["ranks"]) for c in mine] == [(c["text"], c["ranks"]) for c in own]
        for w in p.WIDTHS:
            expected = []
            for text in widths[str(w)]["texts"]:
                if p.candidate_status(text) == "candidate" and p.candidate_key(text) not in expected:
                    expected.append(p.candidate_key(text))
            assert [c["key"] for c in p.width_candidates(mine, w)] == expected
    check(True, "one candidate list per root; each width's candidates are its own distinct outputs in beam order")


def synthetic_branch(rng: random.Random, tactic: str) -> dict:
    # Both keys print every goal, so each key determines the number of goals, as in Lean.
    ok = rng.random() < 0.7
    goals = rng.choice([0, 1, 1, 2])
    text, struct = f"t{goals}-{rng.randrange(2)}", f"s{goals}-{rng.randrange(2)}"
    end = {"goal_count": goals, "key_text": text, "key_struct": struct, "key_raw": text}
    return {"tactic": tactic, "strict_success": ok, "strict": {"endpoint": end if ok else None},
            "lenient": {"executable": ok, "endpoint": end if ok else None}}


def test_measures() -> None:
    import analyze_exp74 as an
    import audit_exp74 as audit
    rng = random.Random(11)
    initial = {"goal_count": 1, "key_text": "t1-0", "key_struct": "s1-0", "key_raw": "t1-0"}
    seen = {"text": 0, "struct": 0, "both": 0}
    for _ in range(300):
        branches = [synthetic_branch(rng, f"tac{i}") for i in range(rng.randrange(1, 12))]
        for rep in ("text", "struct", "both"):
            m = an.measure(branches, initial, "strict", rep, len(branches))
            assert m["nonterminal_positive"] == audit.own_positive(branches, initial, rep)
            seen[rep] += m["nonterminal_positive"]
            if m["k"]:
                assert 0 <= m["duplicate_share"] <= 1 and m["saved_calls"] == len(branches) * (m["k"] - m["u"])
    check(all(seen.values()), f"the measures agree with the audit's own count in all three representations "
                              f"({seen})")


class FakeBackend:
    versions = {"fake": True}

    def encode(self, prompt):
        return prompt, len(prompt.encode()), len(prompt.encode()) > p.MODEL_SPEC["max_input_tokens"]

    def beam(self, encoded, width):
        rng = random.Random(hashlib.sha256(f"{encoded}|{width}".encode()).hexdigest())
        texts = [rng.choice(["simp", "rfl", "exact h", "ring", "intro x", "linarith", "simp_all"]) + f" -- {i % 3}"
                 for i in range(width)]
        return texts, [-0.1 * i for i in range(width)]


def test_generation_and_candidates() -> None:
    import build_exp74_candidates as bc
    import generate_exp74 as gen
    with tempfile.TemporaryDirectory() as tmp:
        root, model = Path(tmp) / "root", Path(tmp) / "model"
        model.mkdir()
        (model / "model.safetensors").write_bytes(b"weights\n")
        entries = [{"root_id": f"pilot:strict_frame:r{i}", "file": f"pilot__strict_frame__r{i}", "frame": "strict_frame",
                    "slug": "a/b", "arm": "pilot", "state": f"x : ℕ\n⊢ x + {i} = x", "state_sha256": None}
                   for i in range(5)]
        for e in entries:
            e["state_sha256"] = p.text_sha256(e["state"])
        p.atomic_jsonl_dump(entries, root / "inputs/pilot.jsonl")
        p.atomic_json_dump(p.seal({"files": {"pilot.jsonl": p.file_sha256(root / "inputs/pilot.jsonl")}}),
                           root / "inputs/receipt.json")
        saved = dict(gen.MODEL_SPEC)
        gen.MODEL_SPEC["files_sha256"] = gen.model_files(model)["files_sha256"]
        try:
            receipt = gen.run(argparse.Namespace(artifact_root=str(root), model_dir=str(model), set="pilot",
                                                 device="cpu", limit=0), lambda path, device: FakeBackend())
        finally:
            gen.MODEL_SPEC.clear()
            gen.MODEL_SPEC.update(saved)
        check(receipt["generation_complete"] is True and receipt["statuses"] == {"ok": 5},
              "the generator writes one output per root with all six widths")
        record = p.read_json(gen.output_path(root, "pilot", entries[0]["file"]))
        assert set(record["widths"]) == {str(w) for w in p.WIDTHS}
        assert all(len(record["widths"][str(w)]["texts"]) == w for w in p.WIDTHS)
        value = bc.build(argparse.Namespace(artifact_root=str(root), set="pilot", force=False))
        rows = p.read_jsonl(root / "candidates/pilot.jsonl")
        check(value["totals"]["roots"] == 5 and all(r["chunks"] == len(p.chunks([c["text"] for c in r["candidates"]]))
                                                    for r in rows),
              "the candidates are frozen per root with their chunks")
        try:
            bc.build(argparse.Namespace(artifact_root=str(root), set="pilot", force=False))
            raise AssertionError("pilot candidates must not be rebuilt without --force")
        except FileExistsError:
            check(True, "built candidates are not overwritten")


def synthetic_endpoint(seed: str) -> dict:
    rng = random.Random(seed)
    goals = rng.choice([0, 1, 1, 2])
    text, struct = f"t{goals}-{rng.randrange(2)}", f"s{goals}-{rng.randrange(2)}"
    return {"goal_count": goals, "key_text": text, "key_struct": struct, "key_raw": text}


def failure_row(entry: dict, model: str, k: int, texts: list[str]) -> dict:
    """What the worker writes after a failed Lean process: no initial_endpoint, no branches."""
    return p.seal({"root_id": entry["root_id"], "model": model, "chunk_index": k, "candidate_order": texts,
                   "process": {"returncode": 137, "timeout": False}, "worker_ok": False,
                   "strict_evaluable": False, "error_type": "lean_process_failure", "branches": []})


def frozen_locks() -> list[dict]:
    """The locks the first package wrote: the changed files with their first SHA-256."""
    locks = p.implementation_locks()
    for lock in locks:
        if lock["path"] in fx.CHANGED_FILES:
            lock["sha256"] = fx.CHANGED_FILES[lock["path"]]
    return locks


def synthetic_row(entry: dict, model: str, k: int, texts: list[str]) -> dict:
    initial = {"goal_count": 1, "key_text": "t1-0", "key_struct": "s1-0", "key_raw": "t1-0"}
    branches = []
    for text in texts:
        ok = random.Random(f"ok|{entry['root_id']}|{text}").random() < 0.75
        end = synthetic_endpoint(f"{entry['root_id']}|{text}") if ok else None
        branches.append({"tactic": text, "strict_success": ok, "strict": {"endpoint": end},
                         "lenient": {"executable": ok, "endpoint": end}})
    return p.seal({"root_id": entry["root_id"], "model": model, "chunk_index": k, "candidate_order": texts,
                   "initial_endpoint": initial, "strict_evaluable": True, "worker_ok": True, "branches": branches})


def synthetic_root(base: Path) -> tuple[Path, Path]:
    """A formal root with beam outputs, candidates, rows and a protocol, and a stand-in Exp67 archive."""
    import zipfile
    root = base / "root"
    vocab = ["simp", "rfl", "ring", "linarith", "omega", "exact h", "norm_num", "aesop", "intro x", "simp_all",
             "nlinarith", "positivity", "constructor", "decide", "exact?", "rw [h]", "simp [h]", "field_simp"]
    frames, arms, slugs = p.FRAMES, ("start", "middle", "other"), ("a/one", "b/two", "c/three")
    entries = []
    for i in range(24):
        entries.append({"root_id": f"r{i}", "file": f"root_{i:02d}", "frame": frames[i % 2], "arm": arms[i % 3],
                        "slug": slugs[(i // 2) % 3], "state": f"x : ℕ\n⊢ x + {i} = x"})
    p.atomic_jsonl_dump(entries, root / "inputs/formal.jsonl")
    rows = []
    for e in entries:
        rng = random.Random(e["root_id"])
        widths = {str(w): {"texts": [rng.choice(vocab) + f" -- {rng.randrange(6)}" for _ in range(w)],
                           "scores": [-0.1 * j for j in range(w)]} for w in p.WIDTHS}
        out = root / "generation/formal" / f"{e['file']}.json"
        p.atomic_json_dump({"root_id": e["root_id"], "widths": widths, "status": "ok"}, out)
        candidates, excluded = p.build_beam_candidates(widths)
        texts = [c["text"] for c in candidates]
        rows.append({"root_id": e["root_id"], "file": e["file"], "excluded": excluded, "candidates": candidates,
                     "chunks": len(p.chunks(texts)), "generation_output_sha256": p.file_sha256(out)})
        for k, chunk in enumerate(p.chunks(texts)):
            tail = Path(p.MODEL) / f"{e['file']}.c{k}.json"
            if e["root_id"] == "r5" and k == 0:
                p.atomic_json_dump({"interrupted": True}, root / "execution/interrupted" / tail)
                continue
            failed = (e["root_id"], k) in (("r7", 0), ("r8", 1))
            row = (failure_row if failed else synthetic_row)(e, p.MODEL, k, chunk)
            p.atomic_json_dump(row, root / "execution/rows" / tail)
    p.atomic_jsonl_dump(rows, root / "candidates/formal.jsonl")
    frozen = ("inputs/formal.jsonl", "candidates/formal.jsonl")
    assert len(p.chunks([c["text"] for c in rows[8]["candidates"]])) >= 2, "r8 needs a second chunk"
    p.atomic_json_dump(p.seal({"implementation_locks": frozen_locks(),
                               "frozen_files": {r: p.file_sha256(root / r) for r in frozen}}),
                       root / "frozen/protocol.json")
    p.atomic_json_dump(p.seal({"protocol_sha256": p.file_sha256(root / "frozen/protocol.json"),
                               "remaining": 0, "execution_complete": True}), root / "execution/summary.json")
    archive = base / "exp67.zip"
    prefix = p.EXP67_RESULTS["prefix"]
    with zipfile.ZipFile(archive, "w") as z:
        crows = []
        for e in entries[:-2]:
            texts = sorted({random.Random(f"{e['root_id']}|{j}").choice(vocab) for j in range(64)})
            crows.append({"root_id": e["root_id"], "model": p.MODEL, "chunks": len(p.chunks(texts)),
                          "candidates": [{"text": t} for t in texts]})
            for k, chunk in enumerate(p.chunks(texts)):
                row = (failure_row if e["root_id"] == "r9" else synthetic_row)(e, p.MODEL, k, chunk)
                z.writestr(prefix + f"execution/rows/{p.MODEL}/{e['file']}.c{k}.json", json.dumps(row))
        z.writestr(prefix + "candidates/formal.jsonl", "".join(json.dumps(r) + "\n" for r in crows))
    return root, archive


def test_fix1_locks() -> None:
    import make_fix1_root_exp74 as mk
    with tempfile.TemporaryDirectory() as tmp:
        first, _ = synthetic_root(Path(tmp))
        protocol = p.read_json(first / "frozen/protocol.json")
        fx.check_frozen_locks(protocol)
        for name, label in (("experiment74_worker.py", "a first root frozen with other execution code"),
                            ("analyze_exp74.py", "a first root frozen with another analysis")):
            bad = json.loads(json.dumps(protocol))
            bad.pop("record_sha256")
            for lock in bad["implementation_locks"]:
                if lock["path"] == name:
                    lock["sha256"] = "0" * 64
            try:
                fx.check_frozen_locks(p.seal(bad))
                raise AssertionError(label)
            except ValueError:
                check(True, f"the fix1 lock check refuses {label}")
        summary = p.read_json(first / "execution/summary.json")
        summary.pop("record_sha256")
        p.atomic_json_dump(p.seal({**summary, "remaining": 3, "execution_complete": False}),
                           first / "execution/summary.json")
        try:
            mk.make(argparse.Namespace(predecessor_root=str(first), artifact_root=str(Path(tmp) / "fix1")))
            raise AssertionError("an unfinished first root")
        except ValueError:
            check(True, "the fix1 root is not made from an unfinished first root")


def test_analysis_and_audit() -> None:
    import shutil
    import analyze_exp74 as an
    import audit_exp74 as audit
    import export_exp74 as ex
    import make_fix1_root_exp74 as mk
    import zipfile
    with tempfile.TemporaryDirectory() as tmp:
        first, archive = synthetic_root(Path(tmp))
        p.atomic_json_dump({"partial": True}, first / "analysis/old.json")
        before = {str(x.relative_to(first)): p.file_sha256(x) for x in first.rglob("*") if x.is_file()}
        root = Path(tmp) / "artifacts/v74/root_fix1"
        receipt = mk.make(argparse.Namespace(predecessor_root=str(first), artifact_root=str(root)))
        check(len(receipt["copied"]) == len(before) - 1 and receipt["not_copied"] == ["analysis/old.json"]
              and not (root / "analysis").exists() and not root.with_name(root.name + ".partial").exists(),
              "the fix1 root holds every file of the first root except its analysis")
        try:
            mk.make(argparse.Namespace(predecessor_root=str(first), artifact_root=str(root)))
            raise AssertionError("the fix1 root must not be made twice")
        except FileExistsError:
            check(True, "an existing fix1 root is never overwritten")
        saved = p.EXP67_RESULTS["sha256"]
        p.EXP67_RESULTS["sha256"] = p.file_sha256(archive)
        try:
            value = an.analyze(argparse.Namespace(artifact_root=str(root), exp67_results=str(archive),
                                                  replicates=40, skip_lock_check=False))
        finally:
            p.EXP67_RESULTS["sha256"] = saved
        eligible = sum(value[f]["eligible"]["strict"] for f in p.FRAMES)
        lenient = sum(value[f]["eligible"]["lenient"] for f in p.FRAMES)
        check(eligible == lenient == 21, f"the analysis runs past rows without initial_endpoint; roots with an "
                                         f"interrupted or a failed chunk are excluded ({eligible} of 24 eligible)")
        outcomes = value["row_outcomes"]
        check(outcomes["rows"].get("lean_process_failure") == 2 and outcomes["rows"].get("interrupted") == 1
              and outcomes["roots_without_initial_endpoint"] == ["r7", "r8"],
              f"the row outcomes are reported ({outcomes['rows']})")
        sample_roots = sum(value[f]["eligible_exp67_samples"]["strict"] for f in p.FRAMES)
        check(sample_roots == 21, f"an Exp67 root with a failed row is excluded from the samples ({sample_roots} of 22)")
        samples = [s for f in p.FRAMES for s in value[f]["summaries"] if s["source"] == an.SAMPLES]
        check(any(s["roots"] for s in samples), "the Exp67 samples enter as their own source")
        result = audit.audit(root)
        check(result["audit_passed"] is True, "the audit passes on the analysis it checks")
        after = {str(x.relative_to(first)): p.file_sha256(x) for x in first.rglob("*") if x.is_file()}
        check(after == before, "the first root is only read")
        exported = ex.export(argparse.Namespace(artifact_root=str(root), out_dir=str(Path(tmp) / "exports")))
        with zipfile.ZipFile(exported) as z:
            names = set(z.namelist())
        check(exported.name == fx.EXPORT_NAME and "artifacts/v74/root_fix1/fix/fix1_receipt.json" in names
              and "code/experiment74_reprover_beam_candidates_fix1/experiment74_fix1.py" in names,
              "the export holds the receipt and the fix1 code")

        bad = Path(tmp) / "artifacts/v74/bad_copy"
        shutil.copytree(root, bad)
        row = next((bad / "execution/rows").rglob("*.json"))
        row.write_text(row.read_text(encoding="utf-8") + " ", encoding="utf-8")
        try:
            an.analyze(argparse.Namespace(artifact_root=str(bad), exp67_results=str(archive), replicates=10,
                                          skip_lock_check=False))
            raise AssertionError("the analysis must refuse a changed copy")
        except ValueError:
            check(True, "the analysis refuses a fix1 root whose copied files changed")
        result = audit.audit(bad)
        check(result["checks"]["fix1_copies_unchanged"] is False and result["audit_passed"] is False,
              "the audit fails when a copied file changes")

        bad = Path(tmp) / "bad_summary"
        shutil.copytree(root, bad)
        summary = p.read_json(bad / "analysis/summary.json")
        for s in summary["strict_frame"]["summaries"]:
            if s["source"] == "64" and s["criterion"] == "strict" and s["arm"] == "all" and s["representation"] == "both":
                s["nonterminal_positive_repository_mean"] = (s["nonterminal_positive_repository_mean"] or 0) + 0.01
        summary.pop("record_sha256")
        p.atomic_json_dump(p.seal(summary), bad / "analysis/summary.json")
        result = audit.audit(bad)
        check(result["checks"]["measures_reconstructed"] is False and result["audit_passed"] is False,
              "the audit fails when a reported rate differs from its recount")

        bad = Path(tmp) / "bad_candidates"
        shutil.copytree(root, bad)
        crows = p.read_jsonl(bad / "candidates/formal.jsonl")
        crows[0]["candidates"] = crows[0]["candidates"][1:] + crows[0]["candidates"][:1]
        p.atomic_jsonl_dump(crows, bad / "candidates/formal.jsonl")
        result = audit.audit(bad)
        check(result["checks"]["candidates_and_rows_consistent"] is False and result["audit_passed"] is False,
              "the audit fails when the frozen candidates do not follow the rule")


if __name__ == "__main__":
    test_files()
    test_constants()
    test_candidates()
    test_measures()
    test_generation_and_candidates()
    test_fix1_locks()
    test_analysis_and_audit()
    print("EXP74 FIX1 STATIC TESTS PASSED")
