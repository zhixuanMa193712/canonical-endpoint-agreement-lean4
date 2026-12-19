"""List every tactic step of every built source file of the 36 repositories.

No tactic is executed: the enumeration worker elaborates each file once, as the
compiler does, and reads the steps from the information trees. A file is
enumerated when it is a source file of the repository itself (the Exp51 path
rules), carries no generated-file header, and was compiled by the repository's
own build (its .olean exists). Every listed file gets a receipt; a file that
fails or times out is recorded and contributes no steps. The command can be
rerun; files already enumerated at the same SHA-256 are skipped.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from experiment66_protocol import (
    ARTIFACT_ROOT, DEFAULT_ENUMERATION_TIMEOUT, DEFAULT_JOBS, ENUMERATE_FILE_NAME, EXCLUDED_PARTS,
    GENERATED_MARKERS,
    PACKAGE_ROOT, PROTOCOL_VERSION, assert_sealed, atomic_json_dump, excluded_source, file_sha256,
    json_sha256, read_json, safe_slug, seal, store_text,
)

LOCK = threading.Lock()


def materialize_enumerator(generated_dir: Path) -> Path:
    generated_dir.mkdir(parents=True, exist_ok=True)
    source = PACKAGE_ROOT / ENUMERATE_FILE_NAME
    target = generated_dir / ENUMERATE_FILE_NAME
    if target.exists():
        if file_sha256(target) != file_sha256(source):
            raise ValueError(f"generated enumeration worker differs from the package copy: {target}")
    else:
        tmp = target.with_suffix(".lean.tmp")
        tmp.write_bytes(source.read_bytes())
        tmp.replace(target)
    return target


def built_olean(project: Path, relative: str) -> bool:
    stem = relative[:-len(".lean")]
    return any((project / base / f"{stem}.olean").is_file()
               for base in (".lake/build/lib/lean", ".lake/build/lib"))


def source_files(project: Path) -> list[tuple[str, Path]]:
    """Lean files of the project, sorted by path text. Directories whose name is
    one of the excluded path parts (for example .lake, .git, test) are not entered;
    every file below them is excluded by the Exp51 path rule anyway."""
    found = []
    for directory, subdirs, names in os.walk(project):
        subdirs[:] = sorted(d for d in subdirs if d.lower() not in EXCLUDED_PARTS)
        for name in names:
            if name.endswith(".lean"):
                path = Path(directory) / name
                if path.is_file():
                    found.append((path.relative_to(project).as_posix(), path))
    return sorted(found)


def file_inventory(project: Path) -> list[dict[str, Any]]:
    rows = []
    for relative, path in source_files(project):
        row: dict[str, Any] = {"path": relative}
        if excluded_source(relative):
            row["status"] = "excluded_path"
        elif relative == "lakefile.lean":
            row["status"] = "lakefile"
        else:
            head = path.read_bytes()[:4096].decode("utf-8", "replace").lower()
            if any(marker in head for marker in GENERATED_MARKERS):
                row["status"] = "generated_header"
            elif not built_olean(project, relative):
                row["status"] = "not_built"
            else:
                row["status"] = "enumerate"
                row["sha256"] = file_sha256(path)
                row["bytes"] = path.stat().st_size
        rows.append(row)
    return rows


def output_path(root: Path, slug: str, relative: str) -> Path:
    return root / "enumeration/files" / safe_slug(slug) / (relative.replace("/", "__") + ".json")


def enumerate_file(root: Path, slug: str, project: Path, worker: Path, item: dict[str, Any],
                   timeout: int) -> dict[str, Any]:
    out = output_path(root, slug, item["path"])
    receipt_path = out.with_name(out.name + ".receipt.json")
    if out.is_file() and receipt_path.is_file():
        receipt = read_json(receipt_path)
        if receipt.get("source_sha256") == item["sha256"] and receipt.get("ok") is True:
            return receipt
    request = out.with_name(out.name + ".request.json")
    request.parent.mkdir(parents=True, exist_ok=True)
    request.write_text(json.dumps({"source": str(project / item["path"]), "output": str(out)}),
                       encoding="utf-8")
    out.unlink(missing_ok=True)
    started = time.monotonic()
    receipt: dict[str, Any] = {"slug": slug, "path": item["path"], "source_sha256": item["sha256"]}
    try:
        proc = subprocess.run(["lake", "env", "lean", "--run", str(worker), str(request)], cwd=project,
                              text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        receipt.update({"returncode": proc.returncode, "timeout": False,
                        "stderr": store_text(root, "enumeration_stderr", proc.stderr[-(1 << 20):])})
    except subprocess.TimeoutExpired as exc:
        err = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        receipt.update({"returncode": None, "timeout": True,
                        "stderr": store_text(root, "enumeration_stderr", err[-(1 << 20):])})
    receipt["seconds"] = round(time.monotonic() - started, 1)
    if file_sha256(project / item["path"]) != item["sha256"]:
        raise ValueError(f"source changed during enumeration: {slug} {item['path']}")
    ok = receipt["returncode"] == 0 and out.is_file()
    if ok:
        value = read_json(out)
        receipt.update({"header_ok": value.get("headerOk") is True,
                        "commands": len(value.get("commands", [])), "nodes": len(value.get("nodes", [])),
                        "output_sha256": file_sha256(out)})
    receipt["ok"] = ok
    atomic_json_dump(receipt, receipt_path)
    return receipt


def run(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    preparation = read_json(root / "environment/preparation.json")
    assert_sealed(preparation, "preparation receipt")
    mapping = read_json(root / "environment/checkout_map.json")["repositories"]
    repositories = read_json(root / "frame/repositories.json")
    if args.only:
        repositories = [r for r in repositories if r["slug"] in set(args.only)]
    worker = materialize_enumerator(root / "generated")
    inventories: dict[str, list[dict[str, Any]]] = {}
    work = []
    for repo in repositories:
        slug = repo["slug"]
        if slug not in mapping:
            inventories[slug] = []
            continue
        project = Path(mapping[slug])
        inventory = file_inventory(project)
        inventories[slug] = inventory
        atomic_json_dump(inventory, root / "enumeration/inventories" / f"{safe_slug(slug)}.json")
        work += [(slug, project, item) for item in inventory if item["status"] == "enumerate"]
    print(f"EXP66-ENUMERATE {len(work)} files in {len(repositories)} repositories", flush=True)
    receipts: dict[tuple[str, str], dict[str, Any]] = {}
    done = 0
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = {pool.submit(enumerate_file, root, slug, project, worker, item, args.timeout): (slug, item)
                   for slug, project, item in work}
        for future in as_completed(futures):
            slug, item = futures[future]
            try:
                receipt = future.result()
            except Exception as exc:  # recorded, never silently dropped
                receipt = {"slug": slug, "path": item["path"], "ok": False, "error": repr(exc)[:2000]}
            with LOCK:
                receipts[(slug, item["path"])] = receipt
                done += 1
            if not receipt.get("ok") or done % 50 == 0:
                print(f"EXP66-ENUMERATE {done}/{len(work)} {slug} {item['path']} ok={receipt.get('ok')} "
                      f"seconds={receipt.get('seconds')}", flush=True)
    per_repo = []
    for repo in sorted(repositories, key=lambda r: r["slug"]):
        slug = repo["slug"]
        inv = inventories.get(slug, [])
        mine = [receipts[(slug, i["path"])] for i in inv if (slug, i["path"]) in receipts]
        statuses: dict[str, int] = {}
        for item in inv:
            statuses[item["status"]] = statuses.get(item["status"], 0) + 1
        per_repo.append({
            "slug": slug, "frame": repo["frame"], "checkout_verified": slug in mapping,
            "files_listed": len(inv), "file_status": dict(sorted(statuses.items())),
            "files_enumerated": sum(r.get("ok") is True and r.get("header_ok") is True for r in mine),
            "files_failed": [r["path"] for r in mine if not (r.get("ok") is True and r.get("header_ok") is True)],
            "inventory_sha256": json_sha256(inv),
        })
    value = seal({
        "version": 1, "protocol_version": PROTOCOL_VERSION,
        "enumeration_worker_sha256": file_sha256(worker),
        "repositories": per_repo,
        "files_to_enumerate": len(work),
        "files_enumerated": sum(r["files_enumerated"] for r in per_repo),
        "file_receipts_sha256": json_sha256(sorted(
            ({k: v for k, v in r.items() if k not in ("seconds", "stderr")} for r in receipts.values()),
            key=lambda r: (r["slug"], r["path"]))),
        "scientific_candidate_tactics_executed": 0,
        "partial": bool(args.only),
    })
    value["enumeration_complete"] = (not args.only and all(r["checkout_verified"] for r in per_repo)
                                     and all(not r["files_failed"] for r in per_repo))
    atomic_json_dump(seal(value), root / "enumeration/receipt.json")
    print(json.dumps({k: value[k] for k in ("files_to_enumerate", "files_enumerated",
                                            "enumeration_complete")}, indent=2), flush=True)
    for r in per_repo:
        if r["files_failed"]:
            print(f"EXP66-ENUMERATE-FAILED {r['slug']} {len(r['files_failed'])} files", flush=True)
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--jobs", type=int, default=DEFAULT_JOBS)
    parser.add_argument("--timeout", type=int, default=DEFAULT_ENUMERATION_TIMEOUT)
    parser.add_argument("--only", nargs="*", help="development only: enumerate these repositories")
    return parser.parse_args()


if __name__ == "__main__":
    run(parse_args())
