"""LeanDojo layer of Exp68: the calls of Exp62 (experiment62_dojo.py), with the local
traced mathlib4 checkout that Exp62 used through EXP62_MATHLIB_REPO."""
from __future__ import annotations

import os
import platform
import sys
import time
from pathlib import Path
from typing import Any, Mapping

from experiment68_protocol import (
    MATHLIB_REPO, PROTOCOL_VERSION, REPO_COMMIT, REPO_URL, VERSION, endpoint_key, json_sha256, seal,
)


def load_lean_dojo() -> dict[str, Any]:
    from lean_dojo import Dojo, LeanGitRepo, Theorem  # type: ignore
    from lean_dojo.interaction.dojo import LeanError, ProofFinished, TacticState  # type: ignore
    try:
        from lean_dojo.interaction.dojo import DojoTacticTimeoutError  # type: ignore
    except ImportError:
        class DojoTacticTimeoutError(TimeoutError):
            pass
    return {"Dojo": Dojo, "LeanGitRepo": LeanGitRepo, "Theorem": Theorem, "LeanError": LeanError,
            "ProofFinished": ProofFinished, "TacticState": TacticState,
            "DojoTacticTimeoutError": DojoTacticTimeoutError}


def canonical_repo(api: dict[str, Any]) -> Any:
    path = Path(MATHLIB_REPO).expanduser().resolve()
    if not (path / ".git").exists():
        raise FileNotFoundError(f"traced mathlib4 checkout not found: {path} (set EXP68_MATHLIB_REPO)")
    repo = api["LeanGitRepo"].from_path(path)
    if repo.commit != REPO_COMMIT:
        raise ValueError(f"local mathlib commit {repo.commit} != {REPO_COMMIT}")
    object.__setattr__(repo, "url", REPO_URL)
    return repo


def theorem_for(api: dict[str, Any], repo: Any, target: Mapping[str, Any]) -> Any:
    return api["Theorem"](repo, str(target["file_path"]), str(target["full_name"]))


def run_tactic(api: dict[str, Any], dojo: Any, state: Any, tactic: str) -> dict[str, Any]:
    started = time.monotonic()
    try:
        result = dojo.run_tac(state, tactic)
    except api["DojoTacticTimeoutError"]:
        return {"kind": "tactic_timeout", "elapsed_seconds_descriptive": time.monotonic() - started}
    except Exception as error:
        return {"kind": "operational_exception", "error_type": type(error).__name__,
                "error_sha256": json_sha256(str(error)), "error_tail": str(error)[-2000:],
                "elapsed_seconds_descriptive": time.monotonic() - started}
    elapsed = time.monotonic() - started
    if isinstance(result, api["ProofFinished"]):
        return {"kind": "proof_finished", "terminal": True, "elapsed_seconds_descriptive": elapsed}
    if isinstance(result, api["TacticState"]):
        text = str(result.pp)
        return {"kind": "tactic_state", "terminal": False, "state_obj": result, "state_text": text,
                "state_sha256": json_sha256(text), "endpoint_key": endpoint_key(text),
                "elapsed_seconds_descriptive": elapsed}
    if isinstance(result, api["LeanError"]):
        return {"kind": "lean_rejection", "error_sha256": json_sha256(str(result.error)),
                "elapsed_seconds_descriptive": elapsed}
    return {"kind": "unexpected_result", "result_type": type(result).__name__,
            "elapsed_seconds_descriptive": elapsed}


def lean_pid(dojo: Any) -> int | None:
    for name in ("proc", "_proc", "process", "_process"):
        pid = getattr(getattr(dojo, name, None), "pid", None)
        if isinstance(pid, int):
            return pid
    return None


def environment_receipt(api: dict[str, Any], repo: Any) -> dict[str, Any]:
    import lean_dojo  # type: ignore
    return seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION, "python": sys.version,
        "platform": platform.platform(), "host": platform.node(),
        "lean_dojo_version": getattr(lean_dojo, "__version__", None),
        "repository_url": str(repo.url), "repository_commit": str(repo.commit),
        "local_repo": str(Path(MATHLIB_REPO).expanduser().resolve()),
        "cache_dir_env": os.environ.get("CACHE_DIR"),
    })
