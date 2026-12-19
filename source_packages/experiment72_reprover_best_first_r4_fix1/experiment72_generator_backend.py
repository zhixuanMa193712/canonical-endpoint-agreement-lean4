"""The ReProver tactic generator on the GPU, by beam search. Runs in the generator environment (PyTorch, transformers).

The model is the ByT5-small tactic generator of LeanDojo (kaiyuy/leandojo-lean4-tacgen-byt5-small), the file
set that Exp67 used. The input is the printed proof state, truncated to 2,300 tokens (bytes) as in Exp67. The
output is 64 sequences by beam search with 64 beams, no sampling, length penalty 0, at most 512 new tokens, as in
ReProver's tactic generator. ``sequences_scores`` with length penalty 0 is the sum of the token log-probabilities
of each sequence. Duplicates and premise marks are removed later (experiment72_protocol.distinct_proposals).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any


class TransformersBackend:
    def __init__(self, model_dir: Path, spec: dict[str, Any], device: str | None = None) -> None:
        import torch
        import transformers
        from transformers import AutoModelForSeq2SeqLM, AutoTokenizer
        self.torch, self.spec = torch, spec
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        dtype = getattr(torch, spec["dtype"])
        major, minor = (int(x) for x in transformers.__version__.split(".")[:2])
        key = "dtype" if (major, minor) >= (4, 56) else "torch_dtype"
        self.tokenizer = AutoTokenizer.from_pretrained(str(model_dir))
        self.model = AutoModelForSeq2SeqLM.from_pretrained(str(model_dir), **{key: dtype})
        if self.model.dtype != dtype:
            raise RuntimeError(f"model loaded as {self.model.dtype}, expected {dtype}")
        self.model.to(self.device).eval()
        self.versions = {"torch": torch.__version__, "transformers": transformers.__version__,
                         "cuda": torch.version.cuda,
                         "device": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "cpu"}

    def generate(self, state: str) -> dict[str, Any]:
        torch, spec = self.torch, self.spec
        limit = spec["max_input_tokens"]
        full = self.tokenizer(state, return_tensors="pt")["input_ids"]
        truncated = full.shape[1] > limit
        if truncated:
            full = self.tokenizer(state, return_tensors="pt", truncation=True, max_length=limit)["input_ids"]
        input_ids = full.to(self.device)
        with torch.inference_mode():
            out = self.model.generate(
                input_ids=input_ids, attention_mask=torch.ones_like(input_ids),
                max_new_tokens=spec["max_new_tokens"], num_beams=spec["num_beams"],
                num_return_sequences=spec["num_return_sequences"], length_penalty=spec["length_penalty"],
                do_sample=spec["do_sample"], early_stopping=spec["early_stopping"],
                output_scores=True, return_dict_in_generate=True)
        texts = self.tokenizer.batch_decode(out.sequences, skip_special_tokens=True)
        scores = [float(x) for x in out.sequences_scores.tolist()]
        return {"texts": texts, "scores": scores, "input_tokens": int(full.shape[1]), "truncated": bool(truncated)}
