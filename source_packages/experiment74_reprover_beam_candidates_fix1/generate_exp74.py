"""Run ReProver's beam search at every root with 2, 4, 8, 16, 32 and 64 beams, on the GPU.

Run with the Exp67 Python environment (PyTorch and transformers):

    $GEN_PY generate_exp74.py --set pilot
    $GEN_PY generate_exp74.py --set formal     # only after freeze_exp74_generation.py

For each root the input is the recorded state (as in Exp67), truncated to 2,300
tokens. For each width w the generator runs beam search with w beams and
returns w sequences (no sampling, length penalty 0, at most 512 new tokens),
with ``sequences_scores``, the sum of the token log-probabilities. Each width
is a separate search; the output of width w is not a prefix of the output of
width 64. Outputs are written per root and the command can be rerun; finished
roots are skipped. Nothing here runs Lean.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
from pathlib import Path
from typing import Any, Callable

from experiment74_protocol import (
    ARTIFACT_ROOT, BEAM, GENERATION_FILES, MODEL, MODEL_DIR, MODEL_SPEC, PROTOCOL_VERSION, WIDTHS, assert_sealed,
    atomic_json_dump, file_sha256, implementation_locks, json_sha256, prompt_for, read_json, read_jsonl, seal,
    text_sha256,
)


def model_files(path: Path) -> dict[str, Any]:
    """SHA-256 of every file of a downloaded model (the rule of Exp67: the .cache folder is skipped)."""
    files = []
    for item in sorted(Path(path).rglob("*")):
        if item.is_file() and not item.relative_to(path).as_posix().startswith(".cache/"):
            files.append({"path": item.relative_to(path).as_posix(), "bytes": item.stat().st_size,
                          "sha256": file_sha256(item)})
    return {"files": files, "files_sha256": json_sha256(files)}


def output_path(root: Path, set_name: str, file: str) -> Path:
    return root / "generation" / set_name / f"{file}.json"


class TransformersBackend:
    def __init__(self, path: Path, device: str):
        import torch
        import transformers
        from transformers import AutoModelForSeq2SeqLM, AutoTokenizer
        self.torch = torch
        self.device = device
        dtype = getattr(torch, MODEL_SPEC["dtype"])
        major, minor = (int(x) for x in transformers.__version__.split(".")[:2])
        key = "dtype" if (major, minor) >= (4, 56) else "torch_dtype"
        self.tokenizer = AutoTokenizer.from_pretrained(str(path))
        self.model = AutoModelForSeq2SeqLM.from_pretrained(str(path), **{key: dtype})
        if self.model.dtype != dtype:
            raise RuntimeError(f"model loaded as {self.model.dtype}, expected {dtype}")
        self.model.to(device).eval()
        self.versions = {"torch": torch.__version__, "transformers": transformers.__version__,
                         "cuda": torch.version.cuda,
                         "device": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "cpu"}

    def encode(self, prompt: str):
        limit = MODEL_SPEC["max_input_tokens"]
        full = self.tokenizer(prompt, return_tensors="pt")["input_ids"]
        truncated = full.shape[1] > limit
        if truncated:
            full = self.tokenizer(prompt, return_tensors="pt", truncation=True, max_length=limit)["input_ids"]
        return full.to(self.device), int(full.shape[1]), bool(truncated)

    def beam(self, input_ids, width: int) -> tuple[list[str], list[float]]:
        torch = self.torch
        with torch.inference_mode():
            out = self.model.generate(
                input_ids=input_ids, attention_mask=torch.ones_like(input_ids),
                max_new_tokens=MODEL_SPEC["max_new_tokens"], num_beams=width, num_return_sequences=width,
                output_scores=True, return_dict_in_generate=True, **BEAM)
        texts = self.tokenizer.batch_decode(out.sequences, skip_special_tokens=True)
        return texts, [float(x) for x in out.sequences_scores.tolist()]


def generate_root(backend: Any, entry: dict[str, Any]) -> dict[str, Any]:
    prompt = prompt_for(entry["state"])
    started = time.monotonic()
    encoded, tokens, truncated = backend.encode(prompt)
    widths = {}
    for width in WIDTHS:
        t0 = time.monotonic()
        texts, scores = backend.beam(encoded, width)
        if len(texts) != width or len(scores) != width:
            raise RuntimeError(f"width {width} returned {len(texts)} sequences")
        widths[str(width)] = {"texts": texts, "scores": scores, "seconds": round(time.monotonic() - t0, 3)}
    return {"root_id": entry["root_id"], "model": MODEL, "state_sha256": entry["state_sha256"],
            "prompt_sha256": text_sha256(prompt), "prompt_tokens": tokens, "prompt_truncated": truncated,
            "widths": widths, "status": "ok", "seconds": round(time.monotonic() - started, 2)}


def check_formal_freeze(root: Path, files: dict[str, Any]) -> dict[str, Any]:
    frozen = read_json(root / "frozen/generation_protocol.json")
    assert_sealed(frozen, "Exp74 generation protocol")
    if frozen["generation_locks"] != implementation_locks(GENERATION_FILES):
        raise ValueError("the generation code changed after the generation freeze")
    if frozen["inputs_receipt_sha256"] != file_sha256(root / "inputs/receipt.json"):
        raise ValueError("the inputs changed after the generation freeze")
    if frozen["model_files_sha256"] != files["files_sha256"]:
        raise ValueError("the model files changed after the generation freeze")
    return frozen


def run(args: argparse.Namespace, backend_factory: Callable[[Path, str], Any] | None = None) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    inputs = read_json(root / "inputs/receipt.json")
    assert_sealed(inputs, "inputs receipt")
    entries = read_jsonl(root / "inputs" / f"{args.set}.jsonl")
    if file_sha256(root / "inputs" / f"{args.set}.jsonl") != inputs["files"][f"{args.set}.jsonl"]:
        raise ValueError("inputs changed after they were built")
    if args.limit:
        entries = entries[:args.limit]
    files = model_files(Path(args.model_dir))
    if files["files_sha256"] != MODEL_SPEC["files_sha256"]:
        raise ValueError(f"the model files in {args.model_dir} are not those of Exp67")
    frozen = check_formal_freeze(root, files) if args.set == "formal" else None
    backend = (backend_factory or (lambda p, d: TransformersBackend(p, d)))(Path(args.model_dir), args.device)
    statuses: dict[str, int] = {}
    started = time.monotonic()
    for n, entry in enumerate(entries, start=1):
        out = output_path(root, args.set, entry["file"])
        if out.is_file() and read_json(out).get("status") == "ok":
            record = read_json(out)
        else:
            try:
                record = generate_root(backend, entry)
            except Exception as exc:  # recorded and retried on the next run
                record = {"root_id": entry["root_id"], "model": MODEL, "status": "error", "error": repr(exc)[:4000]}
            record["set"] = args.set
            atomic_json_dump(record, out)
        statuses[record["status"]] = statuses.get(record["status"], 0) + 1
        if n % 20 == 0 or n == len(entries):
            print(f"EXP74-GENERATE {n}/{len(entries)} {json.dumps(statuses)} "
                  f"elapsed={time.monotonic() - started:.0f}s", flush=True)
    value = seal({
        "version": 1, "protocol_version": PROTOCOL_VERSION, "set": args.set, "model": MODEL,
        "inputs_receipt_sha256": file_sha256(root / "inputs/receipt.json"),
        "generation_protocol_sha256": file_sha256(root / "frozen/generation_protocol.json") if frozen else None,
        "widths": list(WIDTHS), "beam": BEAM, "model_spec": MODEL_SPEC, "model_files": files["files"],
        "model_files_sha256": files["files_sha256"], "versions": getattr(backend, "versions", {}),
        "statuses": statuses, "roots": len(entries), "partial": bool(args.limit),
        "outputs_sha256": json_sha256([file_sha256(output_path(root, args.set, e["file"])) for e in entries]),
        "python": sys.version, "platform": platform.platform(), "host": platform.node(),
        "cuda_visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES"),
    })
    value["generation_complete"] = not value["partial"] and set(statuses) <= {"ok"}
    atomic_json_dump(seal(value), root / "generation" / args.set / "receipt.json")
    print(json.dumps({"set": args.set, "roots": len(entries), "generation_complete": value["generation_complete"],
                      "statuses": statuses}, indent=2))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--model-dir", default=str(MODEL_DIR))
    parser.add_argument("--set", choices=("pilot", "formal"), required=True)
    parser.add_argument("--device", default="cuda")
    parser.add_argument("--limit", type=int, default=0, help="development only: first N roots")
    return parser.parse_args()


if __name__ == "__main__":
    run(parse_args())
