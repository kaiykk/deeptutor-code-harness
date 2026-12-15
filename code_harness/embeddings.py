"""Local-only dense encoders. Never download weights during indexing or a query."""

import hashlib
import os
import re
from functools import cached_property
from pathlib import Path
from typing import Protocol, Sequence

from scripts.stage0_embedding import CACHE, MULTILINGUAL


class Embedder(Protocol):
    model_id: str
    dim: int

    def embed(self, texts: list[str]) -> Sequence[Sequence[float]]: ...


class LocalMultilingualEmbedder:
    model_id = MULTILINGUAL
    dim = 384
    batch_size = 64

    def __init__(self, model_dir: Path | None = None):
        default = CACHE / "multilingual-minilm"
        self.model_dir = Path(model_dir or os.getenv("LOCAL_EMBEDDING_DIR") or default)

    @cached_property
    def _encode(self):
        from scripts.stage0_embedding import load

        if not (self.model_dir / "model_optimized.onnx").is_file():
            raise RuntimeError("Set LOCAL_EMBEDDING_DIR to the staged multilingual ONNX directory")
        return load(self.model_id, self.model_dir)

    def embed(self, texts):
        import numpy as np

        vectors = self._encode(texts)
        if (
            vectors.shape != (len(texts), self.dim)
            or not np.isfinite(vectors).all()
            or not np.all(np.linalg.norm(vectors, axis=1) > 0)
        ):
            raise ValueError("Invalid multilingual embeddings")
        return vectors


class BgeM3Embedder:
    dim = 1024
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

    dim = 256
    model_id = "offline-hash-v1"

    def embed(self, texts):
        result = []
        for text in texts:
            vec = [0.0] * 256
            for word in re.findall(r"\w+", text.casefold()) or [text]:
                vec[hashlib.sha256(word.encode()).digest()[0]] += 1
            result.append(vec)
        return result
