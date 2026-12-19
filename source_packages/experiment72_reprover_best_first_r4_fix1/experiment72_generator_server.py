"""Serve the tactic generator to the search workers over a Unix socket. Started by run_exp72.py.

Run with the generator environment (the Exp67 environment, with PyTorch and
transformers). The server
1. checks that every file of the model folder has the SHA-256 that Exp67
   recorded (files_sha256 of its generation protocol), and refuses otherwise;
2. loads the backend named in experiment72_protocol.GENERATOR_BACKEND;
3. writes a sealed start receipt (model files, library versions, process id);
4. answers requests, one connection at a time: ``generate`` with a state text,
   ``ping``, and ``shutdown``. Messages are JSON bytes, so the two Python
   environments need not share a pickle protocol. The socket lies in a folder
   that only the owner can open; no handshake is used, because the
   authentication handshake of multiprocessing differs between Python versions.
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib
import json
import os
import platform
import sys
import time
from multiprocessing.connection import Listener
from pathlib import Path

from experiment72_protocol import (
    GENERATOR, GENERATOR_BACKEND, PROTOCOL_VERSION, VERSION, atomic_json_dump, model_files, seal,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", required=True)
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--receipt", required=True)
    args = parser.parse_args()
    model_dir = Path(args.model_dir).resolve()
    files = model_files(model_dir)
    if files["files_sha256"] != GENERATOR["files_sha256"]:
        raise SystemExit(f"the model files in {model_dir} are not those of Exp67 "
                         f"({files['files_sha256'][:12]}… != {GENERATOR['files_sha256'][:12]}…)")
    module, name = GENERATOR_BACKEND.split(":")
    backend = getattr(importlib.import_module(module), name)(model_dir, GENERATOR)
    socket = Path(args.socket)
    if socket.exists():
        socket.unlink()
    listener = Listener(str(socket), family="AF_UNIX")
    atomic_json_dump(seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION, "pid": os.getpid(),
        "started_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "python": sys.version, "platform": platform.platform(), "executable": sys.executable,
        "model_dir": str(model_dir), "model_files": files["files"], "model_files_sha256": files["files_sha256"],
        "generator": GENERATOR, "backend": GENERATOR_BACKEND, "versions": getattr(backend, "versions", {}),
        "cuda_visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES"),
    }), args.receipt)
    print(f"EXP72-GENERATOR-READY pid={os.getpid()}", flush=True)
    stop = False
    while not stop:
        conn = listener.accept()
        try:
            while True:
                try:
                    request = json.loads(conn.recv_bytes().decode("utf-8"))
                except EOFError:
                    break
                op = request.get("op")
                if op == "ping":
                    reply = {"ok": True, "pid": os.getpid()}
                elif op == "shutdown":
                    reply, stop = {"ok": True}, True
                elif op == "generate":
                    started = time.monotonic()
                    try:
                        reply = dict(backend.generate(str(request["state"])), ok=True)
                    except Exception as error:  # reported to the worker, which records an operational failure
                        reply = {"ok": False, "error": f"{type(error).__name__}: {error}"[-2000:]}
                    reply["seconds"] = time.monotonic() - started
                else:
                    reply = {"ok": False, "error": f"unknown op {op!r}"}
                conn.send_bytes(json.dumps(reply, ensure_ascii=False).encode("utf-8"))
                if stop:
                    break
        finally:
            conn.close()
    listener.close()


if __name__ == "__main__":
    main()
