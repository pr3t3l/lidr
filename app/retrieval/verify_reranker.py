"""Verify the cross-encoder reranker downloads and loads correctly.

Mirrors the exercise's verification step. Run before measuring:

    uv run python -m app.retrieval.verify_reranker
"""
from __future__ import annotations

from app.retrieval.reranker import RERANKER_MODEL, get_reranker


def main() -> int:
    print(f"Loading reranker: {RERANKER_MODEL} ...")
    model = get_reranker()
    query = "e-commerce platform with shopping cart and checkout payments"
    pairs = [
        (query, "Shopping cart, product catalog and Stripe checkout for an online store."),
        (query, "PSD2 strong customer authentication and OAuth flows for a banking API."),
    ]
    scores = [round(float(s), 4) for s in model.predict(pairs)]
    print(f"relevance scores (relevant first expected): {scores}")
    ok = scores[0] > scores[1]
    print("OK: reranker loaded and ranks the relevant pair higher." if ok else
          "WARNING: reranker loaded but ranking looks off — inspect.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
