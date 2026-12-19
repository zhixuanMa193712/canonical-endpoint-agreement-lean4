import os
import fakesem


class LeanError:
    def __init__(self, error):
        self.error = error


class ProofFinished:
    pass


class TacticState:
    def __init__(self, name, state):
        self.name, self.state = name, state
        self.pp = fakesem.text(name, state)


class DojoTacticTimeoutError(Exception):
    pass


class _Proc:
    pid = os.getpid()


class Dojo:
    def __init__(self, theorem, timeout=None):
        self.theorem, self.timeout, self.proc = theorem, timeout, _Proc()
        if os.environ.get("FAKE_FAIL_THEOREM") == theorem.full_name:
            raise RuntimeError("fake initialization failure")

    def __enter__(self):
        return self, TacticState(self.theorem.full_name, (0, 0, None))

    def __exit__(self, *args):
        return False

    def run_tac(self, state, tactic):
        result = fakesem.step(state.name, state.state, tactic)
        if result[0] == "proved":
            return ProofFinished()
        if result[0] == "state":
            return TacticState(state.name, result[1])
        if result[0] == "timeout":
            raise DojoTacticTimeoutError()
        return LeanError(f"fake error for {tactic}")
