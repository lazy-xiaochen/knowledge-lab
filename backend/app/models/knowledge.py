from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, deferred, mapped_column

from app.models.base import Base, Created, Identity, Timestamps


class Folder(Identity, Timestamps, Base):
    __tablename__ = "folders"
    __table_args__ = (
        UniqueConstraint("id", "owner_id"),
        ForeignKeyConstraint(["parent_id", "owner_id"], ["folders.id", "folders.owner_id"]),
        Index(
            "uq_folders_sibling_name",
            "owner_id",
            "parent_id",
            "name",
            unique=True,
            postgresql_nulls_not_distinct=True,
        ),
        Index("ix_folders_parent_owner", "parent_id", "owner_id"),
        CheckConstraint("parent_id <> id", name="not_self_parent"),
    )

    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    parent_id: Mapped[UUID | None]
    name: Mapped[str] = mapped_column(String(100))


class Tag(Identity, Timestamps, Base):
    __tablename__ = "tags"
    __table_args__ = (UniqueConstraint("owner_id", "name"), UniqueConstraint("id", "owner_id"))

    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(48))


class Document(Identity, Created, Base):
    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("id", "owner_id"),
        ForeignKeyConstraint(["folder_id", "owner_id"], ["folders.id", "folders.owner_id"]),
        Index("ix_documents_owner_folder", "owner_id", "folder_id"),
        Index("ix_documents_owner_edited", "owner_id", "updated_at"),
        Index("ix_documents_owner_viewed", "owner_id", "last_viewed_at"),
        Index("ix_documents_owner_deleted", "owner_id", "deleted_at"),
        Index("ix_documents_owner_title", "owner_id", "title"),
        Index(
            "ix_documents_title_search",
            "title",
            postgresql_using="gin",
            postgresql_ops={"title": "gin_trgm_ops"},
        ),
        Index(
            "ix_documents_body_search",
            "body",
            postgresql_using="gin",
            postgresql_ops={"body": "gin_trgm_ops"},
        ),
        CheckConstraint("revision >= 1", name="positive_revision"),
    )

    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    folder_id: Mapped[UUID | None]
    title: Mapped[str] = mapped_column(String(180))
    body: Mapped[str] = mapped_column(Text, default="")
    revision: Mapped[int] = mapped_column(default=1)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    last_viewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived: Mapped[bool] = mapped_column(default=False)
    favorite: Mapped[bool] = mapped_column(default=False)
    pinned: Mapped[bool] = mapped_column(default=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DocumentTag(Base):
    __tablename__ = "document_tags"
    __table_args__ = (
        ForeignKeyConstraint(
            ["document_id", "owner_id"], ["documents.id", "documents.owner_id"], ondelete="CASCADE"
        ),
        ForeignKeyConstraint(
            ["tag_id", "owner_id"], ["tags.id", "tags.owner_id"], ondelete="CASCADE"
        ),
        Index("ix_document_tags_tag_owner", "tag_id", "owner_id"),
    )

    document_id: Mapped[UUID] = mapped_column(primary_key=True)
    tag_id: Mapped[UUID] = mapped_column(primary_key=True)
    owner_id: Mapped[UUID]


class DocumentLink(Base):
    __tablename__ = "document_links"
    __table_args__ = (
        ForeignKeyConstraint(
            ["source_id", "owner_id"], ["documents.id", "documents.owner_id"], ondelete="CASCADE"
        ),
        ForeignKeyConstraint(
            ["target_id", "owner_id"], ["documents.id", "documents.owner_id"], ondelete="CASCADE"
        ),
        Index("ix_document_links_target_owner", "target_id", "owner_id"),
        CheckConstraint("source_id <> target_id", name="not_self_link"),
    )

    source_id: Mapped[UUID] = mapped_column(primary_key=True)
    target_id: Mapped[UUID] = mapped_column(primary_key=True)
    owner_id: Mapped[UUID]


class Version(Created, Base):
    __tablename__ = "versions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["document_id", "owner_id"], ["documents.id", "documents.owner_id"], ondelete="CASCADE"
        ),
        Index("ix_versions_owner_created", "owner_id", "created_at"),
    )

    document_id: Mapped[UUID] = mapped_column(primary_key=True)
    revision: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[UUID]
    title: Mapped[str] = mapped_column(String(180))
    body: Mapped[str] = mapped_column(Text)


class Attachment(Identity, Created, Base):
    __tablename__ = "attachments"
    __table_args__ = (
        ForeignKeyConstraint(
            ["document_id", "owner_id"], ["documents.id", "documents.owner_id"], ondelete="CASCADE"
        ),
        Index("ix_attachments_document_owner", "document_id", "owner_id"),
        Index("ix_attachments_owner", "owner_id"),
        CheckConstraint("size > 0 AND octet_length(content) = size", name="content_size"),
    )

    owner_id: Mapped[UUID]
    document_id: Mapped[UUID]
    name: Mapped[str] = mapped_column(String(128))
    mime: Mapped[str] = mapped_column(String(40))
    size: Mapped[int] = mapped_column(BigInteger)
    content: Mapped[bytes] = deferred(mapped_column(LargeBinary))
