"""Sample 64 tactics per root from each model, on the GPU.

Run with the Exp67 Python environment (PyTorch and transformers):

    $VENV/bin/python generate_exp67.py --set pilot
    $VENV/bin/python generate_exp67.py --set formal     # only after freeze_exp67_generation.py

For each root and model the prompt is the recorded state (plus ":::" for
BFS-Prover). The 64 samples are drawn in fixed sub-batches whose size depends
only on the prompt length, each with a seed derived from the model, the root
and the sub-batch index, at temperature 1.0, top-p 0.95, no top-k and no
repetition penalty. A causal prompt that does not fit the model's context
together with the new tokens is recorded as too long and gets no samples.
Each distinct sampled token sequence is then scored once under the model
(temperature 1, full distribution), so every sample carries a log-probability.
Outputs are written per root and the command can be rerun; a finished root is
skipped when its record was made under the current rule (same state, same
sub-batches and seeds), and generated again otherwise. Nothing here runs Lean.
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

# Less fragmentation of GPU memory; it changes no computed value. Set before torch is imported.
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

from experiment67_protocol import (  # noqa: E402
    ARTIFACT_ROOT, GENERATION_FILES, MODEL_ORDER, MODEL_ROOT, MODELS, PROTOCOL_VERSION, SAMPLES_PER_ROOT,
    SAMPLING, assert_sealed, atomic_json_dump, file_sha256, implementation_locks, json_sha256, prompt_for,
    read_json, read_jsonl, sample_seed, seal, sub_batches, text_sha256,
)

FINISHED_STATUSES = ("ok", "prompt_too_long")


def reusable(record: dict[str, Any], model: str, entry: dict[str, Any]) -> bool:
    """A finished record made under the current rule for this state."""
    if record.get("status") not in FINISHED_STATUSES or record.get("state_sha256") != entry["state_sha256"]:
        return False
    if record.get("prompt_sha256") != text_sha256(prompt_for(model, entry["state"])):
        return False
    if record["status"] == "ok":
        expected = [{"size": size, "seed": sample_seed(model, entry["root_id"], i)}
                    for i, size in enumerate(sub_batches(MODELS[model]["architecture"], record["prompt_tokens"]))]
        return record.get("sub_batches") == expected
    return True


def model_files(path: Path) -> dict[str, Any]:
    """SHA-256 of every file of a downloaded model, and the revision the download recorded."""
    files = []
    revisions = set()
    for item in sorted(path.rglob("*")):
        if not item.is_file():
            continue
        relative = item.relative_to(path).as_posix()
        if relative.startswith(".cache/"):
            if relative.endswith(".metadata"):
                first = item.read_text(encoding="utf-8", errors="replace").splitlines()[:1]
                if first:
                    revisions.add(first[0].strip())
            continue
        files.append({"path": relative, "bytes": item.stat().st_size, "sha256": file_sha256(item)})
    return {"files": files, "files_sha256": json_sha256(files), "revisions": sorted(revisions)}


def output_path(root: Path, set_name: str, model: str, file: str) -> Path:
    return root / "generation" / set_name / model / f"{file}.json"


def generate_root(backend: Any, model: str, entry: dict[str, Any]) -> dict[str, Any]:
    """Samples of one root; `backend` provides encode, sample and score (see TransformersBackend)."""
    spec = MODELS[model]
    prompt = prompt_for(model, entry["state"])
    started = time.monotonic()
    record: dict[str, Any] = {"root_id": entry["root_id"], "model": model, "prompt_sha256": text_sha256(prompt),
                              "state_sha256": entry["state_sha256"]}
    encoded, prompt_tokens, truncated = backend.encode(prompt)
    record.update({"prompt_tokens": prompt_tokens, "prompt_truncated": truncated})
    limit = backend.max_positions
    if spec["architecture"] == "causal" and limit is not None and prompt_tokens + spec["max_new_tokens"] > limit:
        record.update({"status": "prompt_too_long", "context_limit": limit, "samples": [], "sub_batches": [],
                       "seconds": round(time.monotonic() - started, 2)})
        return record
    samples, batches = [], []
    for index, size in enumerate(sub_batches(spec["architecture"], prompt_tokens)):
        seed = sample_seed(model, entry["root_id"], index)
        batches.append({"size": size, "seed": seed})
        for tokens, finished in backend.sample(encoded, size, seed):
            samples.append({"index": len(samples), "tokens": tokens, "finished": finished})
    if len(samples) != SAMPLES_PER_ROOT:
        raise RuntimeError(f"expected {SAMPLES_PER_ROOT} samples, got {len(samples)}")
    distinct: dict[tuple[int, ...], float | None] = {}
    for s in samples:
        distinct.setdefault((tuple(s["tokens"]), s["finished"]), None)
    try:
        keys = list(distinct)
        for key, value in zip(keys, backend.score(encoded, [list(k[0]) for k in keys], [k[1] for k in keys])):
            distinct[key] = value
        scoring = "ok"
    except Exception as exc:  # the log-probability is descriptive; a failure is recorded, not fatal
        scoring = f"failed: {exc!r}"[:500]
    for s in samples:
        s["logprob"] = distinct[(tuple(s["tokens"]), s["finished"])]
        s["text"] = backend.decode(s["tokens"])
        s["new_tokens"] = len(s["tokens"])
        del s["tokens"]
    record.update({"status": "ok", "sub_batches": batches, "samples": samples, "scoring": scoring,
                   "distinct_token_sequences": len(distinct), "seconds": round(time.monotonic() - started, 2)})
    return record


def package_versions() -> dict[str, str | None]:
    """Installed versions of the packages the generation can load, wherever they are installed."""
    from importlib import metadata
    out: dict[str, str | None] = {}
    for name in ("torch", "transformers", "tokenizers", "safetensors", "huggingface_hub", "accelerate",
                 "numpy", "scipy", "scikit-learn", "sentencepiece", "protobuf"):
        try:
            out[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            out[name] = None
    return out


def python_environment() -> dict[str, Any]:
    """Which interpreter ran the generation and whether it could see packages outside its environment."""
    cfg = Path(sys.prefix) / "pyvenv.cfg"
    system_site = None
    if cfg.is_file():
        for line in cfg.read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition("=")
            if key.strip() == "include-system-site-packages":
                system_site = value.strip().lower() == "true"
    return {"executable": sys.executable, "prefix": sys.prefix, "base_prefix": sys.base_prefix,
            "include_system_site_packages": system_site, "pythonpath": os.environ.get("PYTHONPATH"),
            "pytorch_cuda_alloc_conf": os.environ.get("PYTORCH_CUDA_ALLOC_CONF")}


class TransformersBackend:
    """PyTorch and transformers implementation of encode, sample, score and decode."""

    def __init__(self, model: str, path: Path, device: str):
        import torch
        import transformers
        from transformers import AutoModelForCausalLM, AutoModelForSeq2SeqLM, AutoTokenizer
        self.torch, self.spec, self.device = torch, MODELS[model], device
        self.versions = {"torch": torch.__version__, "transformers": transformers.__version__,
                         "cuda": torch.version.cuda,
                         "device": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "cpu",
                         "packages": package_versions()}
        dtype = getattr(torch, self.spec["dtype"])
        loader = AutoModelForCausalLM if self.spec["architecture"] == "causal" else AutoModelForSeq2SeqLM
        self.tokenizer = AutoTokenizer.from_pretrained(str(path))
        major, minor = (int(x) for x in transformers.__version__.split(".")[:2])
        # transformers renamed torch_dtype to dtype in 4.56; an unknown keyword would be ignored silently.
        key = "dtype" if (major, minor) >= (4, 56) else "torch_dtype"
        self.model = loader.from_pretrained(str(path), **{key: dtype})
        if self.model.dtype != dtype:
            raise RuntimeError(f"model loaded as {self.model.dtype}, expected {dtype}")
        self.model.to(device).eval()
        config = self.model.config
        self.max_positions = getattr(config, "max_position_embeddings", None) \
            if self.spec["architecture"] == "causal" else None
        eos = self.model.generation_config.eos_token_id
        if eos is None:
            eos = self.tokenizer.eos_token_id
        self.eos_ids = set(eos if isinstance(eos, list) else [eos])
        pad = self.tokenizer.pad_token_id
        self.pad_id = pad if pad is not None else min(self.eos_ids)

    def encode(self, prompt: str):
        limit = self.spec["max_input_tokens"]
        full = self.tokenizer(prompt, return_tensors="pt")["input_ids"]
        truncated = limit is not None and full.shape[1] > limit
        if truncated:
            full = self.tokenizer(prompt, return_tensors="pt", truncation=True, max_length=limit)["input_ids"]
        return full.to(self.device), int(full.shape[1]), bool(truncated)

    def sample(self, input_ids, size: int, seed: int) -> list[tuple[list[int], bool]]:
        torch = self.torch
        torch.manual_seed(seed)
        if torch.cuda.is_available():
            torch.cuda.manual_seed_all(seed)
        with torch.inference_mode():
            out = self.model.generate(
                input_ids=input_ids, attention_mask=torch.ones_like(input_ids),
                max_new_tokens=self.spec["max_new_tokens"], num_return_sequences=size,
                pad_token_id=self.pad_id, eos_token_id=sorted(self.eos_ids), **SAMPLING)
        start = input_ids.shape[1] if self.spec["architecture"] == "causal" else 1
        result = []
        for row in out[:, start:].tolist():
            tokens, finished = [], False
            for token in row:
                if token in self.eos_ids:
                    finished = True
                    break
                tokens.append(token)
            result.append((tokens, finished))
        return result

    def score(self, input_ids, sequences: list[list[int]], finished: list[bool]) -> list[float]:
        """Log-probability of each sequence (with its end token when finished), temperature 1."""
        torch = self.torch
        eos = min(self.eos_ids)
        out: list[float] = []
        targets_all = [seq + ([eos] if done else []) for seq, done in zip(sequences, finished)]
        for i in range(0, len(targets_all), 8):
            batch = targets_all[i:i + 8]
            width = max(1, max(len(t) for t in batch))
            with torch.inference_mode():
                if self.spec["architecture"] == "causal":
                    n = input_ids.shape[1]
                    rows = [input_ids[0].tolist() + t + [self.pad_id] * (width - len(t)) for t in batch]
                    ids = torch.tensor(rows, device=self.device)
                    mask = torch.tensor([[1] * (n + len(t)) + [0] * (width - len(t)) for t in batch],
                                        device=self.device)
                    hidden = self.model.base_model(input_ids=ids, attention_mask=mask, use_cache=False).last_hidden_state
                    head = self.model.get_output_embeddings()
                    logits = head(hidden[:, n - 1:n - 1 + width, :]).float()
                else:
                    labels = torch.tensor([t + [-100] * (width - len(t)) for t in batch], device=self.device)
                    enc = input_ids.repeat(len(batch), 1)
                    logits = self.model(input_ids=enc, attention_mask=torch.ones_like(enc), labels=labels,
                                        use_cache=False).logits.float()
                logp = torch.log_softmax(logits, dim=-1)
                for j, t in enumerate(batch):
                    if not t:
                        out.append(0.0)
                        continue
                    idx = torch.tensor(t, device=self.device)
                    out.append(float(logp[j, torch.arange(len(t), device=self.device), idx].sum()))
        return out

    def decode(self, tokens: list[int]) -> str:
        return self.tokenizer.decode(tokens, skip_special_tokens=True)


def check_formal_freeze(root: Path, model_receipts: dict[str, Any]) -> dict[str, Any]:
    frozen = read_json(root / "frozen/generation_protocol.json")
    assert_sealed(frozen, "Exp67 generation protocol")
    if frozen["generation_locks"] != implementation_locks(GENERATION_FILES):
        raise ValueError("the generation code changed after the generation freeze")
    if frozen["inputs_receipt_sha256"] != file_sha256(root / "inputs/receipt.json"):
        raise ValueError("the inputs changed after the generation freeze")
    for model, receipt in model_receipts.items():
        if frozen["models"][model]["files_sha256"] != receipt["files_sha256"]:
            raise ValueError(f"the model files changed after the generation freeze: {model}")
    return frozen


def run(args: argparse.Namespace, backend_factory: Callable[[str, Path, str], Any] | None = None) -> dict[str, Any]:
    root = Path(args.artifact_root).resolve()
    inputs_receipt = read_json(root / "inputs/receipt.json")
    assert_sealed(inputs_receipt, "inputs receipt")
    entries = read_jsonl(root / "inputs" / f"{args.set}.jsonl")
    if file_sha256(root / "inputs" / f"{args.set}.jsonl") != inputs_receipt["files"][f"{args.set}.jsonl"]:
        raise ValueError("inputs changed after they were built")
    if args.limit:
        entries = entries[:args.limit]
    models = args.models or list(MODEL_ORDER)
    model_receipts = {m: model_files(Path(args.model_root) / m) for m in models}
    frozen = check_formal_freeze(root, model_receipts) if args.set == "formal" else None
    factory = backend_factory or (lambda m, p, d: TransformersBackend(m, p, d))
    receipt_models = {}
    for model in models:
        backend = factory(model, Path(args.model_root) / model, args.device)
        statuses: dict[str, int] = {}
        started = time.monotonic()
        for n, entry in enumerate(entries, start=1):
            out = output_path(root, args.set, model, entry["file"])
            if out.is_file() and reusable(read_json(out), model, entry):
                record = read_json(out)
            else:
                try:
                    record = generate_root(backend, model, entry)
                except Exception as exc:  # recorded and retried on the next run
                    record = {"root_id": entry["root_id"], "model": model, "status": "error",
                              "error": repr(exc)[:4000]}
                record["set"] = args.set
                atomic_json_dump(record, out)
            statuses[record["status"]] = statuses.get(record["status"], 0) + 1
            if n % 20 == 0 or n == len(entries):
                print(f"EXP67-GENERATE {model} {n}/{len(entries)} {json.dumps(statuses)} "
                      f"elapsed={time.monotonic() - started:.0f}s", flush=True)
        receipt_models[model] = {**model_receipts[model], "repository": MODELS[model]["repository"],
                                 "statuses": statuses, "versions": getattr(backend, "versions", {}),
                                 "outputs_sha256": json_sha256([
                                     file_sha256(output_path(root, args.set, model, e["file"])) for e in entries])}
        del backend
    value = seal({
        "version": 1, "protocol_version": PROTOCOL_VERSION, "set": args.set,
        "inputs_receipt_sha256": file_sha256(root / "inputs/receipt.json"),
        "generation_protocol_sha256": file_sha256(root / "frozen/generation_protocol.json") if frozen else None,
        "sampling": SAMPLING, "samples_per_root": SAMPLES_PER_ROOT,
        "models": receipt_models, "roots": len(entries), "partial": bool(args.limit or args.models),
        "python": sys.version, "platform": platform.platform(), "host": platform.node(),
        "python_environment": python_environment(),
        "cuda_visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES"),
    })
    value["generation_complete"] = (not value["partial"] and all(
        set(m["statuses"]) <= set(FINISHED_STATUSES) for m in receipt_models.values()))
    atomic_json_dump(seal(value), root / "generation" / args.set / "receipt.json")
    print(json.dumps({"set": args.set, "roots": len(entries), "generation_complete": value["generation_complete"],
                      "statuses": {m: r["statuses"] for m, r in receipt_models.items()}}, indent=2))
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-root", default=str(ARTIFACT_ROOT))
    parser.add_argument("--model-root", default=str(MODEL_ROOT))
    parser.add_argument("--set", choices=("pilot", "formal"), required=True)
    parser.add_argument("--device", default="cuda")
    parser.add_argument("--models", nargs="*", choices=MODEL_ORDER)
    parser.add_argument("--limit", type=int, default=0, help="development only: first N roots")
    return parser.parse_args()


if __name__ == "__main__":
    run(parse_args())
