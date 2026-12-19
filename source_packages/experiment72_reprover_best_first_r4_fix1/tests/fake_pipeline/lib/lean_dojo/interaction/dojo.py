"""A fake of LeanDojo's Dojo with the parts that the Exp72 layer relies on.

Like the real class, it builds the modified file with ``_get_modified_proof``,
talks to a REPL line by line through ``_read_next_line`` and takes
``additional_imports``. The fake REPL answers structure keys only when the
modified file uses the tactic ``exp70_repl`` and imports ``Exp70Repl``, and
"Lean" refuses the file when the module is not on LEAN_PATH.

Two properties of the real Dojo that Exp71 has to respect are enforced here.
- State ids belong to one session: a state of another session is refused.
- After a tactic timeout the session is desynchronized: any later request to it
  fails. (The real Dojo would answer, but with the answer of an earlier request.)

For the fix1 test, three failures of the real Lean can be switched on, each by an
environment variable holding entries "theorem|tactic|minimum level" separated by
";" (FAKE_DRIFT holds theorem names only).
- FAKE_CRASH: the tactic makes Lean crash (the REPL dies, as DojoCrashError).
- FAKE_TIMEOUT: the tactic times out.
- FAKE_DRIFT: in the second and later sessions of a process, the structure keys
  of the theorem differ from those of the first (as when an internal name is
  numbered differently in a fresh process).
"""
import itertools
import json
import os
import fakesem

_SESSIONS = itertools.count(1)
_OPENED = {}


def _entries(name):
    out = []
    for item in os.environ.get(name, "").split(";"):
        if item:
            theorem, tactic, level = item.split("|")
            out.append((theorem, tactic, int(level)))
    return out


def _matches(name, theorem, tactic, state):
    return any(t == theorem and x == tactic.strip() and state[0] >= level for t, x, level in _entries(name))


class LeanError:
    def __init__(self, error):
        self.error = error


class ProofFinished:
    pass


class TacticState:
    def __init__(self, pp, id, message=None):
        self.pp, self.id, self.message = pp, id, message


class ProofGivenUp:
    pass


class DojoTacticTimeoutError(Exception):
    pass


class DojoInitError(Exception):
    pass


class _Proc:
    pid = os.getpid()


class Dojo:
    def __init__(self, entry, timeout=600, additional_imports=[]):
        self.entry, self.timeout, self.additional_imports = entry, timeout, list(additional_imports)
        self.proc, self._states, self._pending, self._exp70 = _Proc(), {}, None, False
        self._session, self._desynchronized = next(_SESSIONS), False
        _OPENED[entry.full_name] = _OPENED.get(entry.full_name, 0) + 1
        self._drift = (entry.full_name in os.environ.get("FAKE_DRIFT", "").split(";")
                       and _OPENED[entry.full_name] > 1)
        if os.environ.get("FAKE_FAIL_THEOREM") == entry.full_name:
            raise RuntimeError("fake initialization failure")

    def _get_imports(self):
        return "\n".join(f"import {m}" for m in ["Lean4Repl"] + self.additional_imports) + "\n\n"

    def _get_modified_proof(self, traced_file):
        return (self._get_imports() + f"theorem {self.entry.full_name} : True := by\n  lean_dojo_repl\n  sorry\n")

    def _answer(self, state, error=None, finished=False):
        """One line of the fake REPL."""
        if error is not None:
            answer = {"sid": None, "tacticState": None, "error": error}
        elif finished:
            answer = {"sid": None, "tacticState": "no goals", "error": None}
        else:
            sid = self._session * 1_000_000 + len(self._states)
            self._states[sid] = state
            answer = {"sid": sid, "tacticState": fakesem.text(self.entry.full_name, state), "error": None}
            if self._exp70:
                key, visited, problem = fakesem.structure(self.entry.full_name, state)
                if self._drift and key is not None:
                    key = key[:-6] + "drift0"
                answer.update({"structKey": key, "structVisited": visited, "structError": problem})
        self._pending = json.dumps(answer, ensure_ascii=False)

    def _read_next_line(self):
        line, self._pending = self._pending, None
        if line is None:
            raise EOFError
        return line, ""

    def __enter__(self):
        code = self._get_modified_proof(None)
        if "exp70_repl" in code:
            if "import Exp70Repl" not in code:
                raise DojoInitError("unknown tactic exp70_repl")
            folders = [d for d in os.environ.get("LEAN_PATH", "").split(os.pathsep) if d]
            if not any(os.path.isfile(os.path.join(d, "Exp70Repl.olean")) for d in folders):
                raise DojoInitError("unknown package 'Exp70Repl'")
            self._exp70 = True
        self._answer(fakesem.INITIAL)
        res = json.loads(self._read_next_line()[0])
        return self, TacticState(res["tacticState"], res["sid"])

    def __exit__(self, *args):
        self._states.clear()
        return False

    def run_tac(self, state, tactic):
        if self._desynchronized:
            raise RuntimeError("fake: a request was sent to a session after a tactic timeout")
        if state.id not in self._states:
            raise RuntimeError("fake: a state of another session was used")
        if tactic.strip() in ("sorry", "admit"):
            return ProofGivenUp()
        current = self._states[state.id]
        if current is not None and _matches("FAKE_CRASH", self.entry.full_name, tactic, current):
            raise RuntimeError("fake Lean crash: Unexpected EOF")
        if current is not None and _matches("FAKE_TIMEOUT", self.entry.full_name, tactic, current):
            self._desynchronized = True
            raise DojoTacticTimeoutError()
        result = fakesem.step(self.entry.full_name, current, tactic)
        if result[0] == "timeout":
            self._desynchronized = True
            raise DojoTacticTimeoutError()
        if result[0] == "proved":
            self._answer(None, finished=True)
        elif result[0] == "state":
            self._answer(result[1])
        else:
            self._answer(None, error=f"fake error for {tactic}")
        res = json.loads(self._read_next_line()[0])
        if res["error"] is not None:
            return LeanError(res["error"])
        if res["tacticState"] == "no goals":
            return ProofFinished()
        return TacticState(res["tacticState"], res["sid"])
