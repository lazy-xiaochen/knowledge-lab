"""Index membership is opt-in. A page keeps its provenance even if indexing is disabled."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import REAL, DateTime, ForeignKey, ForeignKeyConstraint, Index, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Created, Identity, Timestamps


class Source(Base):
    __tablename__ = "ai_sources"
    __table_args__ = (
        ForeignKeyConstraint(
            ["document_id", "owner_id"], ["documents.id", "documents.owner_id"], ondelete="CASCADE"
        ),
        UniqueConstraint("owner_id", "url"),
        Index("ix_ai_jobs", "status", "due"),
    )
    document_id: Mapped[UUID] = mapped_column(primary_key=True)
    owner_id: Mapped[UUID] = mapped_column(primary_key=True)
    url: Mapped[str | None]
    fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fetched_hash: Mapped[str | None]
    status: Mapped[str] = mapped_column(default="off")
    profile: Mapped[str | None]
    lease: Mapped[UUID | None]
    due: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(default=0)
    progress: Mapped[int] = mapped_column(default=0)
    count: Mapped[int] = mapped_column(default=0)
    dimension: Mapped[int] = mapped_column(default=0)
    error: Mapped[str | None]
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Vector(Base):
    __tablename__ = "ai_vectors"
    owner_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    fingerprint: Mapped[str] = mapped_column(primary_key=True)
    embedding: Mapped[list[float]] = mapped_column(ARRAY(REAL))


class Chunk(Identity, Base):
    __tablename__ = "ai_chunks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["document_id", "owner_id"],
            ["ai_sources.document_id", "ai_sources.owner_id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["owner_id", "fingerprint"], ["ai_vectors.owner_id", "ai_vectors.fingerprint"]
        ),
        Index("ix_ai_chunk_doc", "owner_id", "document_id"),
        Index("ix_ai_chunk_vectors", "owner_id", "fingerprint"),
        Index("ix_ai_search", "terms", postgresql_using="gin"),
    )
    document_id: Mapped[UUID]
    owner_id: Mapped[UUID]
    fingerprint: Mapped[str | None]
    attachment_id: Mapped[UUID | None]
    filename: Mapped[str | None]
    section: Mapped[str]
    page: Mapped[int | None]
    position: Mapped[int]
    body: Mapped[str]
    terms: Mapped[str] = mapped_column(TSVECTOR)


class Chat(Identity, Timestamps, Base):
    __tablename__ = "ai_chats"
    __table_args__ = (
        UniqueConstraint("id", "owner_id"),
        Index("ix_ai_chats_owner", "owner_id", "updated_at"),
    )
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    title: Mapped[str]
    request_id: Mapped[UUID | None]
    busy_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Turn(Identity, Created, Base):
    __tablename__ = "ai_turns"
    __table_args__ = (
        ForeignKeyConstraint(
            ["chat_id", "owner_id"], ["ai_chats.id", "ai_chats.owner_id"], ondelete="CASCADE"
        ),
        Index("ix_ai_turns_chat", "owner_id", "chat_id", "created_at"),
    )
    chat_id: Mapped[UUID]
    owner_id: Mapped[UUID]
    question: Mapped[str]
    answer: Mapped[str]
    scope: Mapped[dict] = mapped_column(JSONB)
    evidence: Mapped[list[dict]] = mapped_column(JSONB)
    mode: Mapped[str]
    timings: Mapped[dict] = mapped_column(JSONB)
