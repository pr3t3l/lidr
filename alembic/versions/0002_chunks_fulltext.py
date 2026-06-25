"""chunks full-text: generated tsvector column + GIN index

Revision ID: 0002
Revises: 0001
Create Date: 2026-06-18

Adds a STORED generated `content_tsv` column to `chunks` for the lexical branch
of hybrid search, plus its GIN index.

Text-search configuration: `english`. The exercise's reference corpus is in
Spanish, but THIS project's historical-budget corpus is in English (see
data/budgets_sample.json), so the correct configuration is the one matching the
corpus language. Using `spanish` here would stem English tokens wrongly and hurt
recall. The config is documented as a deliberate, corpus-driven choice.
"""
from alembic import op

# revision identifiers, used by Alembic.
revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

TS_CONFIG = "english"


def upgrade() -> None:
    op.execute(
        f"ALTER TABLE chunks ADD COLUMN content_tsv tsvector "
        f"GENERATED ALWAYS AS (to_tsvector('{TS_CONFIG}', content)) STORED"
    )
    op.create_index(
        "ix_chunks_content_tsv",
        "chunks",
        ["content_tsv"],
        postgresql_using="gin",
    )


def downgrade() -> None:
    op.drop_index("ix_chunks_content_tsv", table_name="chunks")
    op.drop_column("chunks", "content_tsv")
