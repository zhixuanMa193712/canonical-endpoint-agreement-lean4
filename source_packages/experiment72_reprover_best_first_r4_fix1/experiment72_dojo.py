"""LeanDojo layer of Exp72: the calls of Exp70, through the Exp70 REPL, plus a session restart.

LeanDojo's ``Dojo`` is used as it is, with the three small changes of Exp70,
made in a subclass and none in LeanDojo itself.

- The module ``Exp70Repl`` is imported next to ``Lean4Repl`` (LeanDojo's own
  ``additional_imports``), found through ``LEAN_PATH``.
- In the modified theorem file, the tactic ``lean_dojo_repl`` is replaced by
  ``exp70_repl``. Nothing else of the file changes.
- The last line the REPL answered is kept, so that the structure key of the
  new state can be read from it. LeanDojo parses the same line as before.

As in Exp71, ``Session`` holds one open Dojo and can replace it by a fresh one.
LeanDojo does not resynchronize after a tactic exceeds its time limit, so the
later answers of that session may belong to earlier tactics. The search worker
therefore marks the session as stale after a timeout and opens a new one before
it runs another tactic. States of the old session cannot be used in the new
one; they are rebuilt by replaying the path from the initial state.
"""
from __future__ import annotations

import json
import os
import platform
import sys
import time
from pathlib import Path
from typing import Any, Mapping

from experiment72_protocol import (
    MATHLIB_REPO, PROTOCOL_VERSION, REPO_COMMIT, REPO_URL, STRUCTURE_KEY_PREFIX, VERSION, json_sha256, repl_paths,
    seal, text_key, validate_repl,
)

ORIGINAL_TACTIC = "lean_dojo_repl"
EXP70_TACTIC = "exp70_repl"
EXP70_MODULE = "Exp70Repl"


def make_dojo_class(base: Any) -> Any:
    """LeanDojo's Dojo with the Exp70 REPL."""

    class Exp70Dojo(base):  # type: ignore[misc, valid-type]
        exp70_last_line: str | None = None

        def _get_modified_proof(self, traced_file: Any) -> str:
            code = super()._get_modified_proof(traced_file)
            if code.count(ORIGINAL_TACTIC) != 1:
                raise ValueError(f"expected one {ORIGINAL_TACTIC} in the modified file, found "
                                 f"{code.count(ORIGINAL_TACTIC)}")
            if f"import {EXP70_MODULE}" not in code:
                raise ValueError(f"the modified file does not import {EXP70_MODULE}")
            return code.replace(ORIGINAL_TACTIC, EXP70_TACTIC)

        def _read_next_line(self) -> Any:
            self.exp70_last_line = None
            result = super()._read_next_line()
            self.exp70_last_line = result[0]
            return result

    return Exp70Dojo


def load_lean_dojo() -> dict[str, Any]:
    from lean_dojo import Dojo, LeanGitRepo, Theorem  # type: ignore
    from lean_dojo.interaction.dojo import LeanError, ProofFinished, TacticState  # type: ignore
    try:
        from lean_dojo.interaction.dojo import DojoTacticTimeoutError  # type: ignore
    except ImportError:
        class DojoTacticTimeoutError(TimeoutError):
            pass
    try:
        from lean_dojo.interaction.dojo import ProofGivenUp  # type: ignore
    except ImportError:
        class ProofGivenUp:
            pass
    return {"Dojo": make_dojo_class(Dojo), "BaseDojo": Dojo, "LeanGitRepo": LeanGitRepo, "Theorem": Theorem,
            "LeanError": LeanError, "ProofFinished": ProofFinished, "TacticState": TacticState,
            "ProofGivenUp": ProofGivenUp, "DojoTacticTimeoutError": DojoTacticTimeoutError}


def check_lean_dojo_api(api: dict[str, Any]) -> None:
    """The things of LeanDojo's Dojo that the subclass relies on."""
    import inspect
    dojo = api["BaseDojo"]
    missing = [name for name in ("_get_modified_proof", "_read_next_line", "run_tac", "__enter__", "__exit__")
               if not hasattr(dojo, name)]
    if "additional_imports" not in inspect.signature(dojo.__init__).parameters:
        missing.append("additional_imports")
    if missing:
        raise ValueError(f"this LeanDojo does not have what the Exp70 REPL layer needs: {missing}")


def use_repl() -> str:
    """Check the Exp70 REPL build and put it on LEAN_PATH for the Lean processes this process starts."""
    validate_repl()
    lib = repl_paths()["lib"].resolve()
    parts = [str(lib)] + [p for p in os.environ.get("LEAN_PATH", "").split(os.pathsep) if p and p != str(lib)]
    os.environ["LEAN_PATH"] = os.pathsep.join(parts)
    return str(lib)


def canonical_repo(api: dict[str, Any]) -> Any:
    path = Path(MATHLIB_REPO).expanduser().resolve()
    if not (path / ".git").exists():
        raise FileNotFoundError(f"traced mathlib4 checkout not found: {path} (set EXP72_MATHLIB_REPO)")
    repo = api["LeanGitRepo"].from_path(path)
    if repo.commit != REPO_COMMIT:
        raise ValueError(f"local mathlib commit {repo.commit} != {REPO_COMMIT}")
    object.__setattr__(repo, "url", REPO_URL)
    return repo


def theorem_for(api: dict[str, Any], repo: Any, target: Mapping[str, Any]) -> Any:
    return api["Theorem"](repo, str(target["file_path"]), str(target["full_name"]))


def last_structure(dojo: Any) -> dict[str, Any]:
    """The structure fields of the REPL's last answer."""
    line = getattr(dojo, "exp70_last_line", None)
    try:
        answer = json.loads(line) if line else {}
    except json.JSONDecodeError:
        answer = {}
    key = answer.get("structKey")
    if not (isinstance(key, str) and key.startswith(STRUCTURE_KEY_PREFIX)):
        key = None
    error = answer.get("structError")
    return {"struct_key": key, "struct_visited": answer.get("structVisited"),
            "struct_error_sha256": json_sha256(str(error)) if error is not None else None,
            "struct_error_tail": str(error)[-500:] if error is not None else None}


def state_result(dojo: Any, state: Any) -> dict[str, Any]:
    """Text key, structure key and state object of a tactic state just returned by the REPL."""
    text = str(state.pp)
    return {"state_obj": state, "state_text": text, "state_sha256": json_sha256(text), "text_key": text_key(text),
            **last_structure(dojo)}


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
        return {"kind": "tactic_state", "terminal": False, "elapsed_seconds_descriptive": elapsed,
                **state_result(dojo, result)}
    if isinstance(result, api["LeanError"]):
        return {"kind": "lean_rejection", "error_sha256": json_sha256(str(result.error)),
                "elapsed_seconds_descriptive": elapsed}
    if isinstance(result, api.get("ProofGivenUp", ())):
        return {"kind": "proof_given_up", "elapsed_seconds_descriptive": elapsed}
    return {"kind": "unexpected_result", "result_type": type(result).__name__,
            "elapsed_seconds_descriptive": elapsed}


def lean_pid(dojo: Any) -> int | None:
    for name in ("proc", "_proc", "process", "_process"):
        pid = getattr(getattr(dojo, name, None), "pid", None)
        if isinstance(pid, int):
            return pid
    return None


class Session:
    """One open Dojo for one theorem, which can be replaced by a fresh one."""

    def __init__(self, api: dict[str, Any], theorem: Any, tactic_timeout: int) -> None:
        self.api, self.theorem, self.tactic_timeout = api, theorem, tactic_timeout
        self.context: Any = None
        self.dojo: Any = None
        self.generation = -1
        self.stale = False
        self.lean_pids: list[int | None] = []

    def open(self) -> dict[str, Any]:
        """Open a fresh Dojo; return the initial state with its keys."""
        self.close()
        self.context = self.api["Dojo"](self.theorem, timeout=self.tactic_timeout, additional_imports=[EXP70_MODULE])
        self.dojo, initial = self.context.__enter__()
        self.generation += 1
        self.stale = False
        self.lean_pids.append(lean_pid(self.dojo))
        return state_result(self.dojo, initial)

    def close(self) -> None:
        if self.context is not None:
            try:
                self.context.__exit__(None, None, None)
            except Exception:
                pass
        self.context = self.dojo = None

    def run(self, state: Any, tactic: str) -> dict[str, Any]:
        if self.stale:
            raise RuntimeError("a tactic was sent to a session after a timeout")
        result = run_tactic(self.api, self.dojo, state, tactic)
        if result["kind"] == "tactic_timeout":
            self.stale = True
        return result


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
