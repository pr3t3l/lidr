"""Logfire configuration for the graph.

Emits spans to the console by default; if a LOGFIRE_TOKEN is present it also sends
to the Logfire cloud (shareable trace link). httpx instrumentation captures the
OpenAI Responses API calls (the SDK uses httpx); asyncpg captures the retrieval
DB queries. The per-node spans come from `with logfire.span(...)` inside each node.
"""
from __future__ import annotations

import logfire

from app.config import settings

_configured = False


def configure_observability() -> None:
    global _configured
    if _configured:
        return
    logfire.configure(
        service_name="estimator-graph",
        send_to_logfire="if-token-present",
    )
    # Auto-instrumentation is best-effort: the per-node spans (logfire.span in each
    # node) are what the deliverable needs; httpx (captures the OpenAI Responses API
    # calls) and asyncpg are extras that may be absent.
    for instrument in (logfire.instrument_httpx, logfire.instrument_asyncpg):
        try:
            instrument()
        except Exception:  # pragma: no cover - optional extras
            pass
    _configured = True


def pg_checkpointer_uri() -> str:
    """The checkpointer uses psycopg, not asyncpg: strip the SQLAlchemy dialect."""
    return settings.database_url.replace("postgresql+asyncpg://", "postgresql://")
