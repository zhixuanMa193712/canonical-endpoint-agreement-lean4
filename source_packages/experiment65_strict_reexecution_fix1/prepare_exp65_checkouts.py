"""Clone, check and build the 36 repositories of the Exp65 frame.

Each repository is checked out at its frozen commit, every sampled source file
is checked against its archived SHA-256, a source snapshot of the commit is
written with git archive, Mathlib dependents fetch the Mathlib cache, and the
project is built with a fixed time limit. A repository that cannot be prepared
is recorded as such; it is never replaced. Only network acquisition is retried.
The script also records the machine description.

Network: before Lake resolves a repository's dependencies, every package that
is still missing is copied from a local seed directory when one is present
(by default .exp65_package_seed under the checkout root, holding package
directories such as mathlib, batteries and aesop as Lake left them in an
earlier checkout). Lake then only fetches the difference when a pinned revision
differs from the seed, instead of cloning Mathlib once per repository over a
slow link. With a local Mathlib cache in ~/.cache/mathlib, `lake exe cache get`
downloads nothing for revisions it already holds.

Disk: 28 of the 36 repositories depend on the same Mathlib revision. After a
repository is built, identical files under its .lake/packages are replaced by
hard links into one store under the checkout root, so one copy of each file
is kept. Shared files lose their write bits, so a later rebuild that tried to
overwrite one would fail loudly instead of changing another checkout.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from experiment65_protocol import (
    ARTIFACT_ROOT, CHECKOUT_ROOT, DEFAULT_BUILD_TIMEOUT, PROTOCOL_VERSION, TARGET_TOOLCHAIN,
    atomic_json_dump, atomic_write_text, file_sha256, read_json, safe_slug, seal,
)

LOCK = threading.Lock()
SHARE_LOCK = threading.Lock()
SHARE_MIN_BYTES = 4096


def command(args: list[str], cwd: Path | None, timeout: int, log: Path | None = None) -> tuple[int, str]:
    started = time.monotonic()
    try:
        proc = subprocess.run(args, cwd=cwd, text=True, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=timeout)
        code, out = proc.returncode, proc.stdout
    except subprocess.TimeoutExpired as exc:
        code = -9
        out = (exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes)
               else (exc.stdout or "")) + f"\n[EXP65 TIMEOUT after {timeout} s]"
    if log is not None:
        with LOCK:
            log.parent.mkdir(parents=True, exist_ok=True)
            with log.open("a", encoding="utf-8") as handle:
                handle.write(f"$ {' '.join(args)}  (cwd={cwd}, {time.monotonic() - started:.1f} s, rc={code})\n")
                handle.write(out[-200000:] + "\n")
    return code, out


def with_retries(args: list[str], cwd: Path, timeout: int, log: Path, attempts: int = 3) -> tuple[int, int]:
    """Retry network acquisition only."""
    code = 1
    for attempt in range(1, attempts + 1):
        code, _ = command(args, cwd, timeout, log)
        if code == 0:
            return code, attempt
        time.sleep(10 * attempt)
    return code, attempts


def uses_mathlib(project: Path) -> bool:
    manifest = project / "lake-manifest.json"
    if manifest.is_file():
        packages = read_json(manifest).get("packages", [])
        return any(p.get("name") == "mathlib" for p in packages)
    return any("mathlib" in path.read_text(encoding="utf-8").lower()
               for path in (project / "lakefile.lean", project / "lakefile.toml") if path.is_file())


def _content_key(path: Path, mode: int) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return f"{digest.hexdigest()}-{mode & 0o555:03o}"


def share_package_files(project: Path, store: Path) -> dict[str, Any]:
    """Replace identical files under .lake/packages by hard links into one store."""
    packages = project / ".lake" / "packages"
    stats = {"files_seen": 0, "files_linked": 0, "bytes_seen": 0, "bytes_saved": 0}
    if not packages.is_dir():
        return stats
    for path in sorted(p for p in packages.rglob("*") if p.is_file() and not p.is_symlink()):
        info = path.stat()
        if info.st_size < SHARE_MIN_BYTES:
            continue
        stats["files_seen"] += 1
        stats["bytes_seen"] += info.st_size
        key = _content_key(path, info.st_mode)
        target = store / key[:2] / key
        with SHARE_LOCK:
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                os.link(path, target)
                os.chmod(target, info.st_mode & 0o555)
                continue
            if os.path.samefile(path, target):
                continue
            temporary = path.with_name(path.name + ".exp65-link")
            os.link(target, temporary)
            os.replace(temporary, path)
            stats["files_linked"] += 1
            stats["bytes_saved"] += info.st_size
    return stats


def _copy_writable(source: str, target: str) -> None:
    shutil.copy2(source, target)
    os.chmod(target, os.stat(target).st_mode | 0o200)


def seed_packages(project: Path, seed_root: Path, log: Path) -> list[dict[str, Any]]:
    """Copy missing Lake packages from the local seed directory."""
    manifest = project / "lake-manifest.json"
    if not seed_root.is_dir() or not manifest.is_file():
        return []
    seeded = []
    for package in read_json(manifest).get("packages", []):
        name = package.get("name")
        if not name or package.get("type", "git") != "git":
            continue
        source = seed_root / name
        target = project / ".lake" / "packages" / name
        if target.exists() or not (source / ".git").exists():
            continue
        _, seed_rev = command(["git", "rev-parse", "HEAD"], source, 60)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(name + ".exp65-seeding")
        shutil.rmtree(temporary, ignore_errors=True)
        shutil.copytree(source, temporary, symlinks=True, copy_function=_copy_writable)
        temporary.rename(target)
        seeded.append({"name": name, "seed_rev": seed_rev.strip(), "manifest_rev": package.get("rev"),
                       "rev_matches": seed_rev.strip() == package.get("rev")})
    with LOCK:
        with log.open("a", encoding="utf-8") as handle:
            handle.write(f"[EXP65 seeded packages] {json.dumps(seeded)}\n")
    return seeded


def write_source_snapshot(checkout: Path, commit: str, slug: str, artifact_root: Path,
                          log: Path) -> dict[str, Any]:
    """Tracked files at the frozen commit, so the measurement does not depend on GitHub."""
    target = artifact_root / "sources" / f"{safe_slug(slug)}-{commit[:12]}.tar.gz"
    if not target.is_file():
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(target.name + ".tmp")
        code, _ = command(["git", "archive", "--format=tar.gz", f"--prefix={safe_slug(slug)}/",
                           "-o", str(temporary), commit], checkout, 1800, log)
        if code != 0:
            temporary.unlink(missing_ok=True)
            return {"written": False}
        temporary.replace(target)
    return {"written": True, "path": str(target.relative_to(artifact_root)),
            "bytes": target.stat().st_size, "sha256": file_sha256(target)}


def prepare_repository(repo: dict[str, Any], roots: list[dict[str, Any]], checkout_root: Path,
                       artifact_root: Path, build: bool, build_timeout: int,
                       existing: dict[str, Path], share: bool, seed_root: Path) -> dict[str, Any]:
    slug, commit = repo["slug"], repo["commit"]
    log = artifact_root / "logs/prepare" / f"{safe_slug(slug)}.log"
    started = time.monotonic()
    record: dict[str, Any] = {"slug": slug, "frame": repo["frame"], "commit": commit,
                              "log": str(log.relative_to(artifact_root))}
    checkout = existing.get(slug, checkout_root / safe_slug(slug))
    record["reused_existing_checkout"] = slug in existing
    if not checkout.exists():
        code, out = command(["git", "clone", "--filter=blob:none", "--no-checkout", repo["url"],
                             str(checkout)], None, 3600, log)
        if code != 0:
            return {**record, "prepared": False, "stage": "clone"}
    if not (checkout / ".git").exists():
        return {**record, "prepared": False, "stage": "not_a_git_checkout"}
    code, _ = command(["git", "cat-file", "-e", f"{commit}^{{commit}}"], checkout, 60)
    if code != 0:
        with_retries(["git", "fetch", "--depth", "1", "origin", commit], checkout, 3600, log)
    # Always check out explicitly: a clone made with --no-checkout has no working tree yet.
    code, _ = command(["git", "checkout", "--detach", commit], checkout, 600, log)
    if code != 0:
        return {**record, "prepared": False, "stage": "checkout"}
    _, head = command(["git", "rev-parse", "HEAD"], checkout, 60)
    record["head"] = head.strip()
    if record["head"] != commit:
        return {**record, "prepared": False, "stage": "commit_mismatch"}
    project = checkout / repo.get("subdir", ".")
    record["project"] = str(project.resolve())
    toolchain = (project / "lean-toolchain").read_text(encoding="utf-8").strip() \
        if (project / "lean-toolchain").is_file() else None
    record["toolchain"] = toolchain
    files = sorted({r["file_path"]: r["source_file_sha256"] for r in roots}.items())
    mismatched = [path for path, sha in files
                  if not (project / path).is_file() or file_sha256(project / path) != sha]
    record["source_files"] = len(files)
    record["source_hash_mismatches"] = mismatched
    if toolchain != TARGET_TOOLCHAIN or mismatched:
        return {**record, "prepared": False, "stage": "identity"}
    record["source_snapshot"] = write_source_snapshot(checkout, commit, slug, artifact_root, log)
    record["mathlib"] = uses_mathlib(project)
    if build:
        record["seeded_packages"] = seed_packages(project, seed_root, log)
        if record["mathlib"]:
            code, attempts = with_retries(["lake", "exe", "cache", "get"], project, build_timeout, log)
            record["mathlib_cache_get"] = {"returncode": code, "attempts": attempts}
        build_started = time.monotonic()
        code, out = command(["lake", "build"], project, build_timeout, log)
        record["build"] = {"returncode": code, "seconds": round(time.monotonic() - build_started, 1),
                           "timed_out": code == -9}
        if share and code == 0:
            share_started = time.monotonic()
            record["package_sharing"] = share_package_files(project, checkout_root / ".exp65_package_store")
            record["package_sharing"]["seconds"] = round(time.monotonic() - share_started, 1)
    _, status = command(["git", "status", "--porcelain", "--untracked-files=no"], checkout, 120)
    record["tracked_changes"] = [line for line in status.splitlines() if line.strip()]
    manifest = project / "lake-manifest.json"
    record["lake_manifest_sha256_after"] = file_sha256(manifest) if manifest.is_file() else None
    record["seconds"] = round(time.monotonic() - started, 1)
    record["prepared"] = ((not build) or record["build"]["returncode"] == 0) and \
        record["source_snapshot"].get("written") is True
    record["stage"] = "done"
    return record


def machine_receipt(sample_project: Path | None) -> dict[str, Any]:
    def capture(args: list[str], cwd: Path | None = None) -> str:
        if shutil.which(args[0]) is None:
            return f"{args[0]}: not found"
        code, out = command(args, cwd, 300)
        return out.strip()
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


def prepare(args: argparse.Namespace) -> dict[str, Any]:
    artifact_root = Path(args.artifact_root).resolve()
    checkout_root = Path(args.checkout_root).resolve()
    checkout_root.mkdir(parents=True, exist_ok=True)
    repos = read_json(artifact_root / "frame/repositories.json")
    roots = read_json(artifact_root / "frame/roots.json")
    existing = {}
    for item in args.existing or []:
        slug, _, path = item.partition("=")
        existing[slug] = Path(path).resolve()
    if args.only:
        repos = [r for r in repos if r["slug"] in set(args.only)]
    records: dict[str, dict[str, Any]] = {}
    previous = artifact_root / "environment/preparation.json"
    if previous.is_file():
        for row in read_json(previous).get("repositories", []):
            records[row["slug"]] = row
    todo = [r for r in repos if not (records.get(r["slug"], {}).get("prepared") and not args.force)]
    print(f"EXP65-PREPARE {len(todo)} repositories to prepare, {len(repos) - len(todo)} already prepared",
          flush=True)
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = {pool.submit(prepare_repository, repo,
                               [x for x in roots if x["slug"] == repo["slug"]], checkout_root,
                               artifact_root, not args.no_build, args.build_timeout, existing,
                               not args.no_share_packages,
                               Path(args.package_seed).resolve() if args.package_seed
                               else checkout_root / ".exp65_package_seed"): repo
                   for repo in todo}
        for future in as_completed(futures):
            repo = futures[future]
            try:
                row = future.result()
            except Exception as exc:  # recorded, never silently dropped
                row = {"slug": repo["slug"], "frame": repo["frame"], "prepared": False,
                       "stage": "exception", "error": repr(exc)}
            with LOCK:
                records[repo["slug"]] = row
            print(f"EXP65-PREPARE {repo['slug']} prepared={row.get('prepared')} stage={row.get('stage')} "
                  f"seconds={row.get('seconds')}", flush=True)
    all_repos = read_json(artifact_root / "frame/repositories.json")
    ordered = [records[r["slug"]] for r in all_repos if r["slug"] in records]
    mapping = {row["slug"]: row["project"] for row in ordered if row.get("prepared")}
    atomic_json_dump({"repositories": mapping}, artifact_root / "environment/checkout_map.json")
    sample = Path(next(iter(mapping.values()))) if mapping else None
    atomic_json_dump(machine_receipt(sample), artifact_root / "environment/machine.json")
    value = seal({
        "version": 1, "protocol_version": PROTOCOL_VERSION,
        "repositories": ordered,
        "repositories_expected": len(all_repos),
        "repositories_prepared": sum(bool(r.get("prepared")) for r in ordered),
        "checkout_map_sha256": file_sha256(artifact_root / "environment/checkout_map.json"),
        "package_bytes_saved_by_hard_links": sum(
            (r.get("package_sharing") or {}).get("bytes_saved", 0) for r in ordered),
        "source_snapshots": sum(
            (r.get("source_snapshot") or {}).get("written") is True for r in ordered),
        "disk_free_bytes_after": shutil.disk_usage(str(checkout_root)).free,
        "machine_sha256": file_sha256(artifact_root / "environment/machine.json"),
    })
    value["preparation_complete"] = value["repositories_prepared"] == len(all_repos)
    atomic_json_dump(seal(value), artifact_root / "environment/preparation.json")
    print(json.dumps({k: value[k] for k in ("repositories_expected", "repositories_prepared",
                                            "preparation_complete")}, indent=2), flush=True)
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--checkout-root", default=str(CHECKOUT_ROOT))
    parser.add_argument("--jobs", type=int, default=4, help="repositories prepared at the same time")
    parser.add_argument("--build-timeout", type=int, default=DEFAULT_BUILD_TIMEOUT)
    parser.add_argument("--no-build", action="store_true")
    parser.add_argument("--only", action="append", help="prepare only this slug (repeatable)")
    parser.add_argument("--existing", action="append",
                        help="reuse an existing checkout, as slug=/path (repeatable)")
    parser.add_argument("--force", action="store_true", help="prepare again even if already prepared")
    parser.add_argument("--package-seed",
                        help="directory of Lake package directories to copy from (default: "
                             "<checkout root>/.exp65_package_seed)")
    parser.add_argument("--no-share-packages", action="store_true",
                        help="keep a separate copy of every package file in every checkout")
    return parser.parse_args()


if __name__ == "__main__":
    result = prepare(parse_args())
    raise SystemExit(0 if result["preparation_complete"] else 2)
