"""Modelos ORM: `documents` y `chunks` (Sesion 08).

Un presupuesto historico = un `Document`; cada componente del presupuesto =
un `Chunk` con su embedding. La relacion 1:N con `ON DELETE CASCADE` garantiza
que borrar un documento arrastra sus chunks (ver justificacion en el README).

Nota sobre el nombre de columna `metadata`: SQLAlchemy reserva el atributo
`metadata` en la clase declarativa (apunta al objeto `MetaData`). Por eso el
atributo Python se llama `doc_metadata` / `chunk_metadata` y se mapea
explicitamente a la columna SQL `"metadata"` con el primer argumento posicional
de `mapped_column`. Los nombres de columna en la BD siguen siendo los que el
enunciado fija.
"""
from __future__ import annotations

from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

# Dimensionalidad de text-embedding-3-small. Hardcodeada a proposito: cambiarla
# implica re-embedear todo el corpus, no es una decision dinamica.
EMBEDDING_DIM = 1536


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source_path: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    document_type: Mapped[str] = mapped_column(String(50), nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    doc_metadata: Mapped[dict] = mapped_column(
        "metadata", JSONB, server_default="{}", nullable=False
    )

    chunks: Mapped[list["Chunk"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class Chunk(Base):
    __tablename__ = "chunks"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    document_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    chunk_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # nullable: permite insertar el chunk y rellenar el embedding despues si el
    # calculo fallase. En este ejercicio ingestamos chunk+embedding atomicamente.
    embedding: Mapped[list[float] | None] = mapped_column(
        Vector(EMBEDDING_DIM), nullable=True
    )
    chunk_metadata: Mapped[dict] = mapped_column(
        "metadata", JSONB, server_default="{}", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # Sesion 10: columna generada para la rama lexica de la busqueda hibrida.
    # GENERATED ALWAYS ... STORED: Postgres la recalcula al cambiar `content`.
    # Config `english` = idioma del corpus (ver migracion 0002).
    content_tsv: Mapped[str | None] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('english', content)", persisted=True),
        nullable=True,
    )

    document: Mapped["Document"] = relationship(back_populates="chunks")

    # Indice GIN sobre el JSONB: consultar por claves arbitrarias de metadata sin
    # migrar el schema. Los indices btree (document_id, chunk_type) se generan via
    # `index=True`; sus nombres por defecto coinciden con los del enunciado.
    __table_args__ = (
        Index(
            # El nombre de columna en la tabla es "metadata" (el atributo Python
            # chunk_metadata se mapea a esa columna); el Index la referencia por
            # su nombre real.
            "ix_chunks_metadata_gin",
            "metadata",
            postgresql_using="gin",
        ),
        # Sesion 10: indice GIN sobre el tsvector para la busqueda full-text.
        Index(
            "ix_chunks_content_tsv",
            "content_tsv",
            postgresql_using="gin",
        ),
    )
