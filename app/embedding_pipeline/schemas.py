"""Modelos Pydantic v2 del pipeline de embeddings."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, ConfigDict

Sector = Literal[
    "finance",
    "ecommerce",
    "healthcare",
    "industrial",
    "logistics",
    "media",
    "education",
    "saas",
    "other",
]

Complexity = Literal["low", "medium", "high"]


class ClientMetadata(BaseModel):
    model_config = ConfigDict(extra="allow")
    name: str
    sector: Sector
    country: str


class BudgetComponent(BaseModel):
    component_id: str
    name: str
    description: str
    tech_stack: list[str] = Field(default_factory=list)
    estimated_hours: int
    complexity: Complexity
    dependencies: list[str] = Field(default_factory=list)


class Budget(BaseModel):
    budget_id: str
    client_metadata: ClientMetadata
    project_summary: str
    main_technology: str
    year: int
    total_estimated_hours: int
    components: list[BudgetComponent]


class Chunk(BaseModel):
    chunk_id: str
    text: str
    metadata: dict
    token_count: int


class EmbeddedChunk(Chunk):
    embedding: list[float]


# --- Contrato del endpoint POST /embeddings/ingest (Sesion 08) ---
# Pasa de devolver chunks+vectores a persistir un documento con sus chunks y
# devolver solo identificadores y metricas de la ingesta.


class IngestDocumentRequest(BaseModel):
    source_path: str
    document_type: str
    # El presupuesto completo, validado contra el schema Budget. Un documento =
    # un presupuesto historico = N chunks (uno por componente).
    content: Budget


class IngestDocumentResponse(BaseModel):
    document_id: int
    chunks_created: int
    embedding_dimension: int
    ingestion_time_ms: int


class DuplicateDocumentResponse(BaseModel):
    """Body del 409 cuando ya existe un documento con ese source_path."""

    detail: str
    document_id: int
