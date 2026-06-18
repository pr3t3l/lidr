"""Trace helper (Sesion 09): embebe una transcripcion via el modulo de embeddings
del servicio IA e imprime estadisticas del vector resultante.

No es codigo de produccion: es el script de cliente del trace del diagnostico.

Uso:
    uv run python examples/embed_transcript.py examples/transcripts/02_ambiguous.txt
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import tiktoken

# Permite ejecutar el script desde la raiz del repo sin `python -m`.
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.embedding_pipeline.embedder import DEFAULT_MODEL, OpenAIEmbedder  # noqa: E402


def main() -> int:
    path = Path(
        sys.argv[1] if len(sys.argv) > 1 else "examples/transcripts/02_ambiguous.txt"
    )
    text = path.read_text(encoding="utf-8")
    n_tokens = len(tiktoken.encoding_for_model(DEFAULT_MODEL).encode(text))

    vector = OpenAIEmbedder().embed_one(text)
    norm = math.sqrt(sum(x * x for x in vector))

    print(f"file:            {path.as_posix()}")
    print(f"chars:           {len(text)}")
    print(f"approx_tokens:   {n_tokens}")
    print(f"model:           {DEFAULT_MODEL}")
    print(f"embedding_dim:   {len(vector)}")
    print(f"l2_norm:         {norm:.6f}")
    print(f"first_component: {vector[0]:.6f}")
    print(f"last_component:  {vector[-1]:.6f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
