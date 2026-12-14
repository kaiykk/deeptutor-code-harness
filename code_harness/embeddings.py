"""Local-only dense encoders. Never download weights during indexing or a query."""

import hashlib
import os
import re
from functools import cached_property
from pathlib import Path
from typing import Protocol, Sequence


class Embedder(Protocol):
    model_id: str

    def embed(self, texts: list[str]) -> Sequence[Sequence[float]]: ...


class BgeM3Embedder:
    model_id = "BAAI/bge-m3"

    def __init__(self, model_dir: Path | None = None):
        default = Path(__file__).resolve().parents[1] / ".cache/s0/m3"
        self.model_dir = Path(model_dir or os.getenv("BGE_M3_DIR", default))

    @cached_property
    def _encode(self):
        from scripts.stage0_embedding import load

        if not (self.model_dir / "model.onnx").is_file():
            raise RuntimeError("Set BGE_M3_DIR to the staged local ONNX directory")
        return load(self.model_id, self.model_dir)

    def embed(self, texts):
        return self._encode(texts)


class HashEmbedder:
    """Opt-in reproducible test encoder. Never substituted for a missing model."""

    model_id = "offline-hash-v1"

    def embed(self, texts):
        result = []
        for text in texts:
            vec = [0.0] * 256
            for word in re.findall(r"\w+", text.casefold()) or [text]:
                vec[hashlib.sha256(word.encode()).digest()[0]] += 1
            result.append(vec)
        return result
