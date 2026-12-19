"""The search side of the generator: start and stop the server, ask it for proposals, and cache them per root.

Proposals are cached per stage, root and text key, in one sealed file per key
(``<stage>/proposals/<target_id>/<text key>.json``). A file is written once and
never changed. The first search of a root that reaches a text key asks the
generator, with the printed state of the node it is expanding; every later
search of that root, under any policy, reads the file. So two states with equal
text keys, and a fortiori equal both keys, always get the same candidates in the
same order with the same scores.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import time
from multiprocessing.connection import Client
from pathlib import Path
from typing import Any

from experiment72_protocol import (
    GENERATION_TIMEOUT_SECONDS, GENERATOR, GENERATOR_PYTHON, GENERATOR_START_TIMEOUT_SECONDS, MODEL_DIR,
    PACKAGE_ROOT, PROPOSAL_SCHEMA, PROTOCOL_VERSION, VERSION, assert_sealed, atomic_json_dump, distinct_proposals,
    file_sha256, json_sha256, proposal_path, read_json, seal, text_sha256,
)


class GeneratorError(RuntimeError):
    pass


def server_paths(root: Path, stage: str) -> dict[str, Path]:
    base = Path(root) / stage / "generator"
    return {"base": base, "socket": base / "gen.sock", "log": base / "server.log"}


def start_server(root: Path, stage: str, ordinal: int) -> tuple[subprocess.Popen, Path]:
    """Start a generator server; return the process and its sealed start receipt."""
    paths = server_paths(root, stage)
    paths["base"].mkdir(parents=True, exist_ok=True)
    os.chmod(paths["base"], 0o700)  # only the owner can reach the socket
    receipt = paths["base"] / f"start_{ordinal:03d}.json"
    if receipt.exists():
        raise FileExistsError(receipt)
    log = paths["log"].open("a", encoding="utf-8")
    process = subprocess.Popen(
        [str(GENERATOR_PYTHON), str(PACKAGE_ROOT / "experiment72_generator_server.py"), "--socket",
         str(paths["socket"]), "--model-dir", str(MODEL_DIR),
         "--receipt", str(receipt)], cwd=PACKAGE_ROOT, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    deadline = time.monotonic() + GENERATOR_START_TIMEOUT_SECONDS
    while not receipt.exists():
        if process.poll() is not None:
            raise GeneratorError(f"the generator server exited with {process.returncode}; see {paths['log']}")
        if time.monotonic() > deadline:
            stop_server(process)
            raise GeneratorError("the generator server did not start in time")
        time.sleep(0.5)
    value = read_json(receipt)
    assert_sealed(value, "Exp72 generator start receipt")
    if value["model_files_sha256"] != GENERATOR["files_sha256"] or value["generator"] != GENERATOR:
        stop_server(process)
        raise GeneratorError("the generator server does not run the frozen model and settings")
    return process, receipt


def stop_server(process: subprocess.Popen, socket: Path | None = None) -> None:
    if process.poll() is None and socket is not None:
        try:
            conn = Client(str(socket), family="AF_UNIX")
            conn.send_bytes(json.dumps({"op": "shutdown"}).encode("utf-8"))
            conn.recv_bytes()
            conn.close()
            process.wait(timeout=30)
        except Exception:
            pass
    for sig in (signal.SIGTERM, signal.SIGKILL):
        if process.poll() is not None:
            return
        try:
            os.killpg(process.pid, sig)
        except ProcessLookupError:
            return
        try:
            process.wait(timeout=30)
        except subprocess.TimeoutExpired:
            continue


class GeneratorClient:
    def __init__(self, socket: str | Path) -> None:
        self.socket = str(socket)
        self.conn: Any = None

    def _connect(self) -> None:
        if self.conn is None:
            self.conn = Client(self.socket, family="AF_UNIX")

    def request(self, message: dict[str, Any]) -> dict[str, Any]:
        try:
            self._connect()
            self.conn.send_bytes(json.dumps(message, ensure_ascii=False).encode("utf-8"))
            if not self.conn.poll(GENERATION_TIMEOUT_SECONDS):
                raise GeneratorError("the generator did not answer in time")
            reply = json.loads(self.conn.recv_bytes().decode("utf-8"))
        except (OSError, EOFError) as error:
            raise GeneratorError(f"the generator connection failed: {type(error).__name__}: {error}") from error
        if reply.get("ok") is not True:
            raise GeneratorError(str(reply.get("error")))
        return reply

    def close(self) -> None:
        if self.conn is not None:
            try:
                self.conn.close()
            except Exception:
                pass
            self.conn = None


def cached_proposals(root: Path, stage: str, target_id: str, key: str) -> dict[str, Any] | None:
    path = proposal_path(root, stage, target_id, key)
    if not path.is_file():
        return None
    value = read_json(path)
    assert_sealed(value, f"Exp72 proposals {target_id}/{key}")
    if value.get("text_key") != key or value.get("target_id") != target_id:
        raise ValueError(f"Exp72 proposal file {path} belongs to another key")
    return value


def proposals_for(root: Path, stage: str, target_id: str, key: str, state_text: str, client: GeneratorClient | None,
                  generator_receipt_sha256: str) -> tuple[dict[str, Any], bool]:
    """(the proposal record of this text key, whether it was generated now)."""
    found = cached_proposals(root, stage, target_id, key)
    if found is not None:
        return found, False
    if client is None:
        raise GeneratorError("a proposal is missing and no generator is connected")
    reply = client.request({"op": "generate", "state": state_text})
    tactics, scores = distinct_proposals(reply["texts"], reply["scores"])
    value = seal({
        "schema": PROPOSAL_SCHEMA, "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": stage,
        "target_id": target_id, "text_key": key, "input_text": state_text, "input_text_sha256": text_sha256(state_text),
        "input_tokens": reply.get("input_tokens"), "input_truncated": reply.get("truncated"),
        "raw_texts": reply["texts"], "raw_scores": reply["scores"], "tactics": tactics, "scores": scores,
        "proposals_sha256": json_sha256([tactics, scores]), "generator_receipt_sha256": generator_receipt_sha256,
        "generation_seconds_descriptive": reply.get("seconds"),
    })
    path = proposal_path(root, stage, target_id, key)
    if path.exists():
        raise FileExistsError(path)
    atomic_json_dump(value, path)
    return value, True


def proposal_file_sha(root: Path, stage: str, target_id: str, key: str) -> str:
    return file_sha256(proposal_path(root, stage, target_id, key))
