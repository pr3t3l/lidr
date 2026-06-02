"""Compara dos textos calculando la similitud coseno de sus embeddings.

Reusa `OpenAIEmbedder` del pipeline. Similitud coseno implementada a mano
con biblioteca estandar (sin numpy/scipy).

Uso:

    uv run python scripts/compare.py --text-a "..." --text-b "..."

    docker compose exec servicio_ia \\
        python scripts/compare.py --text-a "..." --text-b "..."
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

# Permite invocar el script directamente desde la raiz del repo sin
# requerir `python -m`.
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.embedding_pipeline.embedder import OpenAIEmbedder  # noqa: E402


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if len(a) != len(b):
        raise ValueError(f"vector length mismatch: {len(a)} vs {len(b)}")
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--text-a", required=True)
    parser.add_argument("--text-b", required=True)
    args = parser.parse_args()

    embedder = OpenAIEmbedder()
    vector_a = embedder.embed_one(args.text_a)
    vector_b = embedder.embed_one(args.text_b)
    sim = cosine_similarity(vector_a, vector_b)

    print(f"Text A: {args.text_a}")
    print(f"Text B: {args.text_b}")
    print(f"Cosine similarity: {sim:.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
