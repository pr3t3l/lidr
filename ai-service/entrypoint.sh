#!/bin/sh
set -eu

alembic upgrade head

# The corpus loader is idempotent: existing source paths return 409 and are
# skipped, so restarts do not generate duplicate documents or embeddings.
python ingest_corpus.py

exec uvicorn app.main:app --host 0.0.0.0 --port 8000
