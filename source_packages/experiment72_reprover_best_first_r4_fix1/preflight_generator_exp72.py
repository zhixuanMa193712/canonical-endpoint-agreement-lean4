"""Check the generator before the freeze: start the server, generate for four states, report, stop. Minutes.

The four states are small fixed proof states written here. The report gives
the model files, the library versions, the time per generation and the number
of distinct proposals. It is written to ``preflight/`` and is never read by the
search; no proposal file is written and no Lean runs.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any

from experiment72_generator_client import GeneratorClient, server_paths, start_server, stop_server
from experiment72_protocol import (
    ARTIFACT_ROOT, PROTOCOL_VERSION, VERSION, atomic_json_dump, distinct_proposals, read_json, seal,
)

STATES = [
    "n : ℕ\n⊢ n + 0 = n",
    "α : Type u_1\ns t : Set α\nh : s ⊆ t\n⊢ s ∩ t = s",
    "a b : ℤ\nhab : a < b\n⊢ a + 1 ≤ b",
    "G : Type u_1\ninst✝ : Group G\na b : G\n⊢ (a * b)⁻¹ = b⁻¹ * a⁻¹",
]


def run(root: Path) -> dict[str, Any]:
    out_dir = root / "preflight"
    ordinal = len(list(out_dir.glob("generator_*.json"))) + 1 if out_dir.exists() else 1
    stage = "preflight"
    process, receipt = start_server(root, stage, ordinal)
    rows = []
    try:
        client = GeneratorClient(server_paths(root, stage)["socket"])
        for state in STATES:
            started = time.monotonic()
            reply = client.request({"op": "generate", "state": state})
            tactics, scores = distinct_proposals(reply["texts"], reply["scores"])
            rows.append({"state": state, "seconds": time.monotonic() - started, "raw": len(reply["texts"]),
                         "distinct": len(tactics), "first": tactics[:8], "first_scores": scores[:8]})
        client.close()
    finally:
        stop_server(process, server_paths(root, stage)["socket"])
    value = seal({"version": VERSION, "protocol_version": PROTOCOL_VERSION, "generator_start_receipt": read_json(receipt),
                  "generations": rows})
    atomic_json_dump(value, out_dir / f"generator_{ordinal:03d}.json")
    print(json.dumps({"versions": value["generator_start_receipt"].get("versions"),
                      "generations": [{k: r[k] for k in ("seconds", "raw", "distinct", "first")} for r in rows]},
                     indent=2, ensure_ascii=False))
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    run(Path(parser.parse_args().artifact_root).resolve())
