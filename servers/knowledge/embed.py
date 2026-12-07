"""Local text embeddings (fastembed, ONNX; no GPU, no API key).

The model is downloaded once into KNOWLEDGE_MODEL_DIR (baked into the Docker image at build).
Run `python -m servers.knowledge.embed` to download it ahead of time.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Protocol

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MODEL = "BAAI/bge-small-en-v1.5"  # 384 dimensions, about 65 MB


class Embedder(Protocol):
    name: str

    def embed_documents(self, texts: list[str]) -> np.ndarray: ...

    def embed_query(self, text: str) -> np.ndarray: ...


def _normalize(m: np.ndarray) -> np.ndarray:
    m = np.asarray(m, dtype=np.float32)
    norms = np.linalg.norm(m, axis=-1, keepdims=True)
    return m / np.where(norms == 0, 1, norms)


class FastEmbedder:
    """Loads the model on first use, so a server that only reads files starts fast."""

    def __init__(self, model: str | None = None, cache_dir: Path | None = None) -> None:
        self.name = model or os.environ.get("KNOWLEDGE_EMBED_MODEL", DEFAULT_MODEL)
        self.cache_dir = cache_dir or Path(
            os.environ.get("KNOWLEDGE_MODEL_DIR", ROOT / "data" / "models")
        )
        self._model = None

    @property
    def model(self):
        if self._model is None:
            from fastembed import TextEmbedding

            self._model = TextEmbedding(self.name, cache_dir=str(self.cache_dir))
        return self._model

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, 0), dtype=np.float32)
        return _normalize(np.stack(list(self.model.passage_embed(texts))))

    def embed_query(self, text: str) -> np.ndarray:
        return _normalize(np.stack(list(self.model.query_embed([text])))[0])


if __name__ == "__main__":
    e = FastEmbedder()
    print(f"{e.name}: {e.embed_query('warm-up').shape[0]} dimensions, cached in {e.cache_dir}")
