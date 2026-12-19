"""Verify the Exp65 checkouts for Exp73 and record the machine. Nothing is rebuilt.

The repository list and commits come from the exported Exp65 results (the archive is checked
against its SHA-256). The checkout paths come from the Exp65 artifact root on this machine.
Every checkout must be at its frozen commit with no change to a tracked file; a checkout that
fails is recorded and its repository contributes no roots. Exp73 draws new roots from the 32
strict-frame repositories; the follow-up on Exp69 pairs also uses the 4 of the case series.
"""
from __future__ import annotations

import argparse
import json
import platform
import shutil
import socket
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

from experiment73_protocol import (
    ARCHIVES, ARTIFACT_ROOT, EXP65_ROOT, EXPECTED_REPOSITORIES, MZX_ROOT, PROTOCOL_VERSION, TARGET_TOOLCHAIN,
    atomic_json_dump, file_sha256, read_json, seal,
)

EXP65_RESULTS = ARCHIVES["exp65"]


def locate_exp65_results(explicit: str | None) -> Path:
    candidates = [Path(explicit)] if explicit else [
        MZX_ROOT / "exports" / EXP65_RESULTS["name"], MZX_ROOT / EXP65_RESULTS["name"]]
    for path in candidates:
        if path.is_file():
            observed = file_sha256(path)
            if observed != EXP65_RESULTS["sha256"]:
                raise ValueError(f"Exp65 results archive hash mismatch: {path} {observed}")
            return path.resolve()
    raise FileNotFoundError(f"Exp65 results not found; pass --exp65-results. Tried: {candidates}")


def command(args: list[str], cwd: Path | None, timeout: int = 300) -> tuple[int, str]:
    try:
        proc = subprocess.run(args, cwd=cwd, text=True, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=timeout)
        return proc.returncode, proc.stdout
    except (OSError, subprocess.TimeoutExpired) as exc:
        return -1, repr(exc)


def machine_receipt(sample_project: Path | None) -> dict[str, Any]:
    def capture(args: list[str], cwd: Path | None = None) -> str:
        if shutil.which(args[0]) is None:
            return f"{args[0]}: not found"
        return command(args, cwd)[1].strip()
    receipt = {
        "hostname": socket.gethostname(), "platform": platform.platform(),
        "python": sys.version, "uname": capture(["uname", "-a"]), "lscpu": capture(["lscpu"]),
        "free_g": capture(["free", "-g"]), "nvidia_smi": capture(["nvidia-smi"]),
        "pip_freeze": capture([sys.executable, "-m", "pip", "freeze"]),
        "elan": capture(["elan", "--version"]),
        "disk_free_bytes": shutil.disk_usage(str(Path.cwd())).free,
    }
    if sample_project is not None:
        receipt["lean_version"] = capture(["lean", "--version"], sample_project)
        receipt["lake_version"] = capture(["lake", "--version"], sample_project)
    return receipt


def verify(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    results = locate_exp65_results(args.exp65_results)
    prefix = EXP65_RESULTS["prefix"]
    with zipfile.ZipFile(results) as archive:
        repositories = json.loads(archive.read(prefix + "frame/repositories.json").decode("utf-8"))
    for frame, expected in EXPECTED_REPOSITORIES.items():
        if sum(r["frame"] == frame for r in repositories) != expected:
            raise ValueError(f"{frame}: repository count differs in the Exp65 frame")
    exp65_map = read_json(Path(args.exp65_root) / "environment/checkout_map.json")["repositories"]
    rows, mapping = [], {}
    for repo in repositories:
        slug = repo["slug"]
        record: dict[str, Any] = {"slug": slug, "frame": repo["frame"], "commit": repo["commit"]}
        project = Path(exp65_map[slug]).resolve() if slug in exp65_map else None
        record["project"] = str(project) if project else None
        if project is None or not project.is_dir():
            rows.append({**record, "verified": False, "reason": "no Exp65 checkout"})
            continue
        code, head = command(["git", "rev-parse", "HEAD"], project)
        record["head"] = head.strip()
        code_s, status = command(["git", "status", "--porcelain", "--untracked-files=no"], project)
        record["tracked_changes"] = [x for x in status.splitlines() if x.strip()] if code_s == 0 else ["<git status failed>"]
        toolchain = project / "lean-toolchain"
        record["toolchain"] = toolchain.read_text(encoding="utf-8").strip() if toolchain.is_file() else None
        record["verified"] = bool(code == 0 and record["head"] == repo["commit"]
                                  and not record["tracked_changes"]
                                  and record["toolchain"] == TARGET_TOOLCHAIN)
        if not record["verified"]:
            record["reason"] = "commit, tracked files or toolchain differ"
        else:
            mapping[slug] = str(project)
        rows.append(record)
    atomic_json_dump(repositories, root / "environment/repositories.json")
    atomic_json_dump({"repositories": mapping}, root / "environment/checkout_map.json")
    sample = Path(next(iter(mapping.values()))) if mapping else None
    atomic_json_dump(machine_receipt(sample), root / "environment/machine.json")
    value = seal({
        "version": 1, "protocol_version": PROTOCOL_VERSION,
        "exp65_results": {"path": str(results), "sha256": EXP65_RESULTS["sha256"]},
        "exp65_root": str(Path(args.exp65_root).resolve()),
        "repositories": rows,
        "repositories_expected": len(repositories),
        "repositories_verified": len(mapping),
        "repositories_sha256": file_sha256(root / "environment/repositories.json"),
        "checkout_map_sha256": file_sha256(root / "environment/checkout_map.json"),
        "machine_sha256": file_sha256(root / "environment/machine.json"),
    })
    value["verification_complete"] = value["repositories_verified"] == len(repositories)
    atomic_json_dump(seal(value), root / "environment/preparation.json")
    print(json.dumps({k: value[k] for k in ("repositories_expected", "repositories_verified",
                                            "verification_complete")}, indent=2))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--exp65-root", default=str(EXP65_ROOT))
    parser.add_argument("--exp65-results")
    return parser.parse_args()


if __name__ == "__main__":
    verify(parse_args())
