"""Sample tactics from BFS-Prover-V2 at the Exp73 roots or anchors, on the GPU.

Run with the Exp67 generation environment (PyTorch and transformers):

    $MZX_ROOT/exp67_env/bin/python generate_exp73.py --stage pilot --what roots
    $MZX_ROOT/exp67_env/bin/python generate_exp73.py --stage pilot --what anchors

Roots: 64 samples per root with the settings of Exp67 (prompt = printed state + ":::",
temperature 1.0, top-p 0.95, no top-k, no repetition penalty, at most 128 new tokens), in
sub-batches of 32, 16 or 8 chosen by the prompt length, each with a seed derived from the root.
Anchors: 16 samples per anchor with the settings of Exp69 (one batch, two of 8 above 2,048
prompt tokens). A prompt that does not fit the context with the new tokens is recorded as too
long and gets no samples. The model files must be those of Exp67 and Exp69. The command can be
rerun; an item finished under the current rule is kept. Nothing here runs Lean.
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

from experiment73_protocol import (  # noqa: E402
    ARTIFACT_ROOT, GENERATION_MODEL, GENERATION_SPEC, MODEL_ROOT, PROTOCOL_VERSION, SAMPLES_PER_ANCHOR,
    SAMPLES_PER_ROOT, SAMPLING, STAGES, VERSION, anchor_sub_batches, atomic_json_dump, file_sha256, json_sha256,
    model_tactics, prompt_for, read_jsonl, root_file, root_sub_batches, sample_seed, sealed_receipt, seal,
    text_sha256,
)

FINISHED = ("ok", "prompt_too_long")
WHAT = {"roots": {"receipt": "receipt.json", "items": "roots.jsonl", "id": "root_id",
                  "count": SAMPLES_PER_ROOT, "batches": root_sub_batches},
        "anchors": {"receipt": "pairs_receipt.json", "items": "anchors.jsonl", "id": "anchor_id",
                    "count": SAMPLES_PER_ANCHOR, "batches": anchor_sub_batches}}
GENERATION_FILES = ("experiment73_protocol.py", "generate_exp73.py")


def reusable(record: dict[str, Any], item: dict[str, Any], what: str) -> bool:
    spec = WHAT[what]
    if record.get("status") not in FINISHED or record.get("state_sha256") != item["state_sha256"]:
        return False
    if record.get("prompt_sha256") != text_sha256(prompt_for(item["state"])):
        return False
    if record["status"] == "ok":
        expected = [{"size": s, "seed": sample_seed(what, item[spec["id"]], i)}
                    for i, s in enumerate(spec["batches"](record["prompt_tokens"]))]
        return record.get("sub_batches") == expected
    return True


def generate_item(backend: Any, item: dict[str, Any], what: str) -> dict[str, Any]:
    spec = WHAT[what]
    item_id = item[spec["id"]]
    prompt = prompt_for(item["state"])
    started = time.monotonic()
    record: dict[str, Any] = {"item_id": item_id, "what": what, "model": GENERATION_MODEL,
                              "prompt_sha256": text_sha256(prompt), "state_sha256": item["state_sha256"]}
    encoded, prompt_tokens = backend.encode(prompt)
    record["prompt_tokens"] = prompt_tokens
    limit = backend.max_positions
    if limit is not None and prompt_tokens + GENERATION_SPEC["max_new_tokens"] > limit:
        record.update({"status": "prompt_too_long", "context_limit": limit, "samples": [], "sub_batches": [],
                       "tactics": [], "seconds": round(time.monotonic() - started, 2)})
        return record
    samples, batches = [], []
    for index, size in enumerate(spec["batches"](prompt_tokens)):
        seed = sample_seed(what, item_id, index)
        batches.append({"size": size, "seed": seed})
        for tokens, finished in backend.sample(encoded, size, seed):
            samples.append({"index": len(samples), "text": backend.decode(tokens), "new_tokens": len(tokens),
                            "finished": finished})
    if len(samples) != spec["count"]:
        raise RuntimeError(f"expected {spec['count']} samples, got {len(samples)}")
    record.update({"status": "ok", "sub_batches": batches, "samples": samples, "tactics": model_tactics(samples),
                   "seconds": round(time.monotonic() - started, 2)})
    return record


class TransformersBackend:
    """PyTorch and transformers encode, sample and decode for BFS-Prover-V2 (as in Exp67 and Exp69)."""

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


def output_path(root: Path, stage: str, what: str, item_id: str) -> Path:
    return root / "generation" / stage / what / f"{root_file(item_id)}.json"


def run(args: argparse.Namespace, backend_factory: Callable[[Path, str], Any] | None = None,
        expected_model_sha256: str | None = None) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    spec = WHAT[args.what]
    receipt_path = root / "frame" / args.stage / spec["receipt"]
    sealed_receipt(receipt_path, f"Exp73 {args.stage} {args.what} receipt")
    items = read_jsonl(root / "frame" / args.stage / spec["items"])
    model_path = Path(args.model_root) / GENERATION_MODEL
    files = model_files(model_path)
    if files["files_sha256"] != (expected_model_sha256 or GENERATION_SPEC["files_sha256"]):
        raise ValueError(f"the model files in {model_path} are not those of Exp67 and Exp69")
    backend = (backend_factory or (lambda p, d: TransformersBackend(p, d)))(model_path, args.device)
    statuses: dict[str, int] = {}
    started = time.monotonic()
    for n, item in enumerate(items, start=1):
        out = output_path(root, args.stage, args.what, item[spec["id"]])
        if out.is_file() and reusable(json.loads(out.read_text(encoding="utf-8")), item, args.what):
            record = json.loads(out.read_text(encoding="utf-8"))
        else:
            try:
                record = generate_item(backend, item, args.what)
            except Exception as exc:  # recorded and generated again on the next run
                record = {"item_id": item[spec["id"]], "what": args.what, "status": "error", "error": repr(exc)[:4000]}
            record["stage"] = args.stage
            atomic_json_dump(record, out)
        statuses[record["status"]] = statuses.get(record["status"], 0) + 1
        if n % 50 == 0 or n == len(items):
            print(f"EXP73-GENERATE {args.stage} {args.what} {n}/{len(items)} {json.dumps(statuses)} "
                  f"elapsed={time.monotonic() - started:.0f}s", flush=True)
    value = seal({
        "version": VERSION, "protocol_version": PROTOCOL_VERSION, "stage": args.stage, "what": args.what,
        "frame_receipt_sha256": file_sha256(receipt_path),
        "model": GENERATION_MODEL, "repository": GENERATION_SPEC["repository"],
        "model_files_sha256": files["files_sha256"], "model_files": files["files"],
        "versions": getattr(backend, "versions", {}), "sampling": SAMPLING, "samples_per_item": spec["count"],
        "items": len(items), "statuses": statuses, "complete": set(statuses) <= set(FINISHED),
        "outputs_sha256": json_sha256([file_sha256(output_path(root, args.stage, args.what, i[spec["id"]]))
                                       for i in items]),
        "generation_locks": [{"path": f, "sha256": file_sha256(Path(__file__).resolve().parent / f)}
                             for f in GENERATION_FILES],
        "python": sys.version, "platform": platform.platform(), "host": platform.node(),
    })
    atomic_json_dump(value, root / "generation" / args.stage / f"{args.what}_receipt.json")
    print(json.dumps({k: value[k] for k in ("stage", "what", "items", "statuses", "complete")}, indent=2))
    return value


def load_generation(root: Path, stage: str, what: str) -> dict[str, dict[str, Any]]:
    """item id -> generation record, after checking the receipt is complete and current."""
    spec = WHAT[what]
    receipt = sealed_receipt(root / "generation" / stage / f"{what}_receipt.json", f"Exp73 {stage} {what} generation")
    if receipt.get("complete") is not True:
        raise ValueError(f"the Exp73 {stage} {what} generation is not complete")
    if receipt["frame_receipt_sha256"] != file_sha256(root / "frame" / stage / spec["receipt"]):
        raise ValueError(f"the Exp73 {stage} {what} generation belongs to another frame")
    items = read_jsonl(root / "frame" / stage / spec["items"])
    if receipt["outputs_sha256"] != json_sha256([file_sha256(output_path(root, stage, what, i[spec["id"]]))
                                                 for i in items]):
        raise ValueError(f"the Exp73 {stage} {what} generation outputs changed")
    return {i[spec["id"]]: json.loads(output_path(root, stage, what, i[spec["id"]]).read_text(encoding="utf-8"))
            for i in items}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--model-root", default=str(MODEL_ROOT))
    parser.add_argument("--stage", choices=STAGES, required=True)
    parser.add_argument("--what", choices=tuple(WHAT), required=True)
    parser.add_argument("--device", default="cuda")
    return parser.parse_args()


if __name__ == "__main__":
    run(parse_args())
