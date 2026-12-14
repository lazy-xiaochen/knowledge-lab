"""Add optional knowledge indexing and evidence-backed conversations."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_chats",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=True),
        sa.Column("busy_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"], ["users.id"], name=op.f("fk_ai_chats_owner_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_chats")),
        sa.UniqueConstraint("id", "owner_id", name=op.f("uq_ai_chats_id_owner_id")),
    )
    op.create_index("ix_ai_chats_owner", "ai_chats", ["owner_id", "updated_at"], unique=False)
    op.create_table(
        "ai_vectors",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("fingerprint", sa.String(), nullable=False),
        sa.Column("embedding", postgresql.ARRAY(sa.REAL()), nullable=False),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["users.id"],
            name=op.f("fk_ai_vectors_owner_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("owner_id", "fingerprint", name=op.f("pk_ai_vectors")),
    )
    op.create_table(
        "ai_turns",
        sa.Column("chat_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("question", sa.String(), nullable=False),
        sa.Column("answer", sa.String(), nullable=False),
        sa.Column("scope", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("mode", sa.String(), nullable=False),
        sa.Column("timings", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["chat_id", "owner_id"],
            ["ai_chats.id", "ai_chats.owner_id"],
            name=op.f("fk_ai_turns_chat_id_owner_id_ai_chats"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_turns")),
    )
    op.create_index(
        "ix_ai_turns_chat", "ai_turns", ["owner_id", "chat_id", "created_at"], unique=False
    )
    op.create_table(
        "ai_sources",
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("url", sa.String(), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("fetched_hash", sa.String(), nullable=True),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("profile", sa.String(), nullable=True),
        sa.Column("lease", sa.Uuid(), nullable=True),
        sa.Column("due", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("progress", sa.Integer(), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("dimension", sa.Integer(), nullable=False),
        sa.Column("error", sa.String(), nullable=True),
        sa.Column("indexed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["document_id", "owner_id"],
            ["documents.id", "documents.owner_id"],
            name=op.f("fk_ai_sources_document_id_owner_id_documents"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("document_id", "owner_id", name=op.f("pk_ai_sources")),
        sa.UniqueConstraint("owner_id", "url", name=op.f("uq_ai_sources_owner_id_url")),
    )
    op.create_index("ix_ai_jobs", "ai_sources", ["status", "due"], unique=False)
    op.create_table(
        "ai_chunks",
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("fingerprint", sa.String(), nullable=True),
        sa.Column("attachment_id", sa.Uuid(), nullable=True),
        sa.Column("filename", sa.String(), nullable=True),
        sa.Column("section", sa.String(), nullable=False),
        sa.Column("page", sa.Integer(), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("body", sa.String(), nullable=False),
        sa.Column("terms", postgresql.TSVECTOR(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["document_id", "owner_id"],
            ["ai_sources.document_id", "ai_sources.owner_id"],
            name=op.f("fk_ai_chunks_document_id_owner_id_ai_sources"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["owner_id", "fingerprint"],
            ["ai_vectors.owner_id", "ai_vectors.fingerprint"],
            name=op.f("fk_ai_chunks_owner_id_fingerprint_ai_vectors"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_chunks")),
    )
    op.create_index("ix_ai_chunk_doc", "ai_chunks", ["owner_id", "document_id"], unique=False)
    op.create_index("ix_ai_chunk_vectors", "ai_chunks", ["owner_id", "fingerprint"], unique=False)
    op.create_index("ix_ai_search", "ai_chunks", ["terms"], unique=False, postgresql_using="gin")


def downgrade() -> None:
    op.drop_index("ix_ai_search", table_name="ai_chunks", postgresql_using="gin")
    op.drop_index("ix_ai_chunk_vectors", table_name="ai_chunks")
    op.drop_index("ix_ai_chunk_doc", table_name="ai_chunks")
    op.drop_table("ai_chunks")
    op.drop_index("ix_ai_jobs", table_name="ai_sources")
    op.drop_table("ai_sources")
    op.drop_index("ix_ai_turns_chat", table_name="ai_turns")
    op.drop_table("ai_turns")
    op.drop_table("ai_vectors")
    op.drop_index("ix_ai_chats_owner", table_name="ai_chats")
    op.drop_table("ai_chats")
