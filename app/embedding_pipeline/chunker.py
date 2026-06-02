"""Chunker estructural para presupuestos JSON.

Granularidad: un componente de un presupuesto = un chunk. Se prepende
el contexto del presupuesto padre (project_summary, sector, year, main
tech) al texto del chunk para que un componente "Authentication backend"
no pierda la traza de a que cliente/sector pertenece. Esto se conecta
con el concepto de contextual chunk headers visto en el material asincrono.

Decision explicita: no hay overlap ni fixed-size splitting de descripciones
largas. Si una descripcion fuese excepcionalmente larga, queda visible
en el campo `token_count` del chunk para discutirlo en directo.
"""
from __future__ import annotations

import tiktoken

from app.embedding_pipeline.schemas import Budget, BudgetComponent, Chunk

EMBEDDING_MODEL_FOR_TOKENS = "text-embedding-3-small"


def _format_chunk_text(budget: Budget, component: BudgetComponent) -> str:
    return (
        f"[Project: {budget.project_summary}]\n"
        f"[Client sector: {budget.client_metadata.sector} | "
        f"Year: {budget.year} | Main tech: {budget.main_technology}]\n\n"
        f"Component: {component.name}\n"
        f"Description: {component.description}\n"
        f"Tech stack: {', '.join(component.tech_stack)}\n"
        f"Complexity: {component.complexity}\n"
        f"Estimated hours: {component.estimated_hours}"
    )


def _build_metadata(budget: Budget, component: BudgetComponent) -> dict:
    return {
        "budget_id": budget.budget_id,
        "component_id": component.component_id,
        "client_sector": budget.client_metadata.sector,
        "main_technology": budget.main_technology,
        "year": budget.year,
        "complexity": component.complexity,
        "estimated_hours": component.estimated_hours,
    }


class JSONStructuralChunker:
    """Un componente del presupuesto = un chunk.

    El tokenizador se resuelve una vez por instancia. text-embedding-3-small
    usa el encoding `cl100k_base` (igual que gpt-3.5/4); si tiktoken no
    reconoce el modelo (versiones antiguas), caemos al encoding por nombre.
    """

    def __init__(self) -> None:
        try:
            self._encoding = tiktoken.encoding_for_model(EMBEDDING_MODEL_FOR_TOKENS)
        except KeyError:
            self._encoding = tiktoken.get_encoding("cl100k_base")

    def _count_tokens(self, text: str) -> int:
        return len(self._encoding.encode(text))

    def chunk(self, budgets: list[Budget]) -> list[Chunk]:
        chunks: list[Chunk] = []
        for budget in budgets:
            for component in budget.components:
                text = _format_chunk_text(budget, component)
                chunks.append(
                    Chunk(
                        chunk_id=f"{budget.budget_id}::{component.component_id}",
                        text=text,
                        metadata=_build_metadata(budget, component),
                        token_count=self._count_tokens(text),
                    )
                )
        return chunks
