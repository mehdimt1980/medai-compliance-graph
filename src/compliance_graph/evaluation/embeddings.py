"""Sentence embeddings for semantic matching (local model via sentence-transformers).

Model choice: ``intfloat/multilingual-e5-base`` (MIT, 278M parameters, 768 dimensions). It runs
on CPU, puts English and German text in one vector space (German regulation texts can be
added later without re-embedding everything), and is the same model planned for the Neo4j
vector index. E5 models expect a "query: " prefix for symmetric similarity tasks.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Protocol


class Embedder(Protocol):
    name: str

    def embed(self, texts: list[str], prefix: str = "query: ") -> list[list[float]]: ...


class E5Embedder:
    def __init__(self, model_name: str, cache_dir: Path | None = None) -> None:
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:  # pragma: no cover - depends on optional extra
            raise RuntimeError(
                "sentence-transformers is not installed: run `uv sync --extra embeddings`."
            ) from exc
        self.name = model_name
        self._model = SentenceTransformer(
            model_name, cache_folder=str(cache_dir) if cache_dir else None, device="cpu"
        )

    def embed(self, texts: list[str], prefix: str = "query: ") -> list[list[float]]:
        """``prefix``: "query: " for symmetric similarity and search queries, "passage: " for
        documents to be retrieved (the e5 convention)."""
        vectors = self._model.encode(
            [f"{prefix}{t}" for t in texts], normalize_embeddings=True, batch_size=32
        )
        return [list(map(float, v)) for v in vectors]


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0
