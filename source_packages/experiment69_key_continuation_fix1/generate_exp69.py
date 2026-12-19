"""Sample 16 tactics from BFS-Prover-V2 at every Exp69 anchor state, on the GPU.

Run with the Exp67 generation environment (PyTorch and transformers):

    $MZX_ROOT/exp67_env/bin/python generate_exp69.py --stage pilot
    $MZX_ROOT/exp67_env/bin/python generate_exp69.py --stage formal

The prompt is the printed state of the anchor plus ":::", as in Exp67. The 16 samples are drawn
in one batch (two of 8 above 2,048 prompt tokens), each batch with a seed derived from the anchor,
at temperature 1.0, top-p 0.95, no top-k and no repetition penalty. A prompt that does not fit
the context with the 128 new tokens is recorded as too long and gets no samples. The distinct
sampled tactics are the model continuations of the anchor's groups. The command can be rerun;
an anchor finished under the current rule is kept. Nothing here runs Lean or reads an outcome.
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

os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

from experiment69_protocol import (  # noqa: E402
    ARTIFACT_ROOT, GENERATION_MODEL, GENERATION_SPEC, MODEL_ROOT, PROTOCOL_VERSION, SAMPLES_PER_ANCHOR, SAMPLING,
    STAGES, VERSION, assert_sealed, atomic_json_dump, file_sha256, json_sha256, model_continuations, prompt_for,
    read_json, read_jsonl, sample_seed, seal, sub_batches, text_sha256,
)

FINISHED = ("ok", "prompt_too_long")
GENERATION_FILES = ("experiment69_protocol.py", "build_exp69_frame.py", "generate_exp69.py")


def reusable(record: dict[str, Any], anchor: dict[str, Any]) -> bool:
    if record.get("status") not in FINISHED or record.get("state_sha256") != anchor["state_sha256"]:
        return False
    if record.get("prompt_sha256") != text_sha256(prompt_for(anchor["state"])):
        return False
    if record["status"] == "ok":
        expected = [{"size": s, "seed": sample_seed(anchor["anchor_id"], i)}
                    for i, s in enumerate(sub_batches(record["prompt_tokens"]))]
        return record.get("sub_batches") == expected
    return True


def generate_anchor(backend: Any, anchor: dict[str, Any]) -> dict[str, Any]:
    prompt = prompt_for(anchor["state"])
    started = time.monotonic()
    record: dict[str, Any] = {"anchor_id": anchor["anchor_id"], "root_id": anchor["root_id"], "model": GENERATION_MODEL,
                              "prompt_sha256": text_sha256(prompt), "state_sha256": anchor["state_sha256"]}
    encoded, prompt_tokens = backend.encode(prompt)
    record["prompt_tokens"] = prompt_tokens
    limit = backend.max_positions
    if limit is not None and prompt_tokens + GENERATION_SPEC["max_new_tokens"] > limit:
        record.update({"status": "prompt_too_long", "context_limit": limit, "samples": [], "sub_batches": [],
                       "continuations": [], "seconds": round(time.monotonic() - started, 2)})
        return record
    samples, batches = [], []
    for index, size in enumerate(sub_batches(prompt_tokens)):
        seed = sample_seed(anchor["anchor_id"], index)
        batches.append({"size": size, "seed": seed})
        for tokens, finished in backend.sample(encoded, size, seed):
            samples.append({"index": len(samples), "text": backend.decode(tokens), "new_tokens": len(tokens),
                            "finished": finished})
    if len(samples) != SAMPLES_PER_ANCHOR:
        raise RuntimeError(f"expected {SAMPLES_PER_ANCHOR} samples, got {len(samples)}")
    record.update({"status": "ok", "sub_batches": batches, "samples": samples,
                   "continuations": model_continuations(samples), "seconds": round(time.monotonic() - started, 2)})
    return record


class TransformersBackend:
    """PyTorch and transformers encode, sample and decode for BFS-Prover-V2 (as in Exp67)."""

    def __init__(self, path: Path, device: str):
        import torch
        import transformers
        from transformers import AutoModelForCausalLM, AutoTokenizer
        self.torch, self.device = torch, device
        self.versions = {"torch": torch.__version__, "transformers": transformers.__version__,
                         "cuda": torch.version.cuda,
                         "device": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "cpu"}
        dtype = getattr(torch, GENERATION_SPEC["dtype"])
        self.tokenizer = AutoTokenizer.from_pretrained(str(path))
        major, minor = (int(x) for x in transformers.__version__.split(".")[:2])
        key = "dtype" if (major, minor) >= (4, 56) else "torch_dtype"
        self.model = AutoModelForCausalLM.from_pretrained(str(path), **{key: dtype})
        if self.model.dtype != dtype:
            raise RuntimeError(f"model loaded as {self.model.dtype}, expected {dtype}")
        self.model.to(device).eval()
        self.max_positions = getattr(self.model.config, "max_position_embeddings", None)
        eos = self.model.generation_config.eos_token_id
        if eos is None:
            eos = self.tokenizer.eos_token_id
        self.eos_ids = set(eos if isinstance(eos, list) else [eos])
        pad = self.tokenizer.pad_token_id
        self.pad_id = pad if pad is not None else min(self.eos_ids)

    def encode(self, prompt: str):
        ids = self.tokenizer(prompt, return_tensors="pt")["input_ids"]
        return ids.to(self.device), int(ids.shape[1])

    def sample(self, input_ids, size: int, seed: int) -> list[tuple[list[int], bool]]:
        torch = self.torch
        torch.manual_seed(seed)
        if torch.cuda.is_available():
            torch.cuda.manual_seed_all(seed)
        with torch.inference_mode():
            out = self.model.generate(input_ids=input_ids, attention_mask=torch.ones_like(input_ids),
                                      max_new_tokens=GENERATION_SPEC["max_new_tokens"], num_return_sequences=size,
                                      pad_token_id=self.pad_id, eos_token_id=sorted(self.eos_ids), **SAMPLING)
        result = []
        for row in out[:, input_ids.shape[1]:].tolist():
            tokens, finished = [], False
            for token in row:
                if token in self.eos_ids:
                    finished = True
                    break
                tokens.append(token)
            result.append((tokens, finished))
        return result

    def decode(self, tokens: list[int]) -> str:
        return self.tokenizer.decode(tokens, skip_special_tokens=True)


def model_files(path: Path) -> dict[str, Any]:
    files = [{"path": p.relative_to(path).as_posix(), "bytes": p.stat().st_size, "sha256": file_sha256(p)}
             for p in sorted(path.rglob("*")) if p.is_file() and not p.relative_to(path).as_posix().startswith(".cache/")]
    return {"files": files, "files_sha256": json_sha256(files)}


def output_path(root: Path, stage: str, anchor_id: str) -> Path:
    return root / "generation" / stage / f"{anchor_id}.json"


def run(args: argparse.Namespace, backend_factory: Callable[[Path, str], Any] | None = None) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    receipt = read_json(root / "frame/receipt.json")
    assert_sealed(receipt, "Exp69 frame receipt")
    path = root / "frame" / f"anchors_{args.stage}.jsonl"
    if file_sha256(path) != receipt["files"][path.name]:
        raise ValueError("the Exp69 anchors changed after the frame was built")
    anchors = read_jsonl(path)
    model_path = Path(args.model_root) / GENERATION_MODEL
    files = model_files(model_path)
    backend = (backend_factory or (lambda p, d: TransformersBackend(p, d)))(model_path, args.device)
    statuses: dict[str, int] = {}
    started = time.monotonic()
    for n, anchor in enumerate(anchors, start=1):
        out = output_path(root, args.stage, anchor["anchor_id"])
        if out.is_file() and reusable(read_json(out), anchor):
            record = read_json(out)
        else:
            try:
                record = generate_anchor(backend, anchor)
            except Exception as exc:  # recorded and generated again on the next run
                record = {"anchor_id": anchor["anchor_id"], "status": "error", "error": repr(exc)[:4000]}
            record["stage"] = args.stage
            atomic_json_dump(record, out)
        statuses[record["status"]] = statuses.get(record["status"], 0) + 1
        if n % 50 == 0 or n == len(anchors):
            print(f"EXP69-GENERATE {args.stage} {n}/{len(anchors)} {json.dumps(statuses)} "
                  f"elapsed={time.monotonic() - started:.0f}s", flush=True)
    value = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": args.stage,
        "frame_receipt_sha256": file_sha256(root / "frame/receipt.json"),
        "model": GENERATION_MODEL, "repository": GENERATION_SPEC["repository"], "model_files": files,
        "versions": getattr(backend, "versions", {}), "sampling": SAMPLING, "samples_per_anchor": SAMPLES_PER_ANCHOR,
        "anchors": len(anchors), "statuses": statuses,
        "complete": set(statuses) <= set(FINISHED),
        "outputs_sha256": json_sha256([file_sha256(output_path(root, args.stage, a["anchor_id"])) for a in anchors]),
        "generation_locks": [{"path": f, "sha256": file_sha256(Path(__file__).resolve().parent / f)}
                             for f in GENERATION_FILES],
        "python": sys.version, "platform": platform.platform(), "host": platform.node(),
    })
    atomic_json_dump(value, root / "generation" / args.stage / "receipt.json")
    print(json.dumps({k: value[k] for k in ("stage", "anchors", "statuses", "complete")}, indent=2))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--model-root", default=str(MODEL_ROOT))
    parser.add_argument("--stage", choices=STAGES, required=True)
    parser.add_argument("--device", default="cuda")
    return parser.parse_args()


if __name__ == "__main__":
    run(parse_args())
