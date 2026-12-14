import re
from uuid import UUID

from markdown_it import MarkdownIt
from sqlalchemy import delete, exists, select
from sqlalchemy.orm import Session, aliased

from app.core.errors import conflict, missing
from app.models.base import now
from app.models.knowledge import Document, DocumentLink, DocumentTag, Tag, Version
from app.rag import indexing
from app.repositories import knowledge
from app.schemas.knowledge import (
    DocumentCreate,
    DocumentOut,
    DocumentPatch,
    Edge,
    Graph,
    Links,
    Reference,
)

markdown = MarkdownIt("commonmark", {"html": False})
document_link = re.compile(r"/documents/([a-f0-9-]{36})\Z", re.I)


def check_revision(item: Document, expected: int) -> None:
    if item.revision != expected:
        raise conflict("文档已更新，请先对比服务器版本", "revision_conflict")


def update_tags(db: Session, item: Document, tag_ids: list[UUID]) -> None:
    selected = set(tag_ids)
    allowed = set(
        db.scalars(select(Tag.id).where(Tag.owner_id == item.owner_id, Tag.id.in_(selected)))
    )
    if allowed != selected:
        raise missing()
    db.execute(
        delete(DocumentTag).where(
            DocumentTag.document_id == item.id,
            DocumentTag.owner_id == item.owner_id,
        )
    )
    db.add_all(
        DocumentTag(owner_id=item.owner_id, document_id=item.id, tag_id=tag_id)
        for tag_id in selected
    )


def save_snapshot(db: Session, item: Document) -> None:
    indexing.changed(db, item)
    db.add(
        Version(
            owner_id=item.owner_id,
            document_id=item.id,
            revision=item.revision,
            title=item.title,
            body=item.body,
        )
    )
    targets = set()
    for block in markdown.parse(item.body):
        for token in block.children or ():
            match = document_link.fullmatch(token.attrGet("href") or "")
            if token.type == "link_open" and match:
                try:
                    targets.add(UUID(match[1]))
                except ValueError:
                    continue
    targets.discard(item.id)
    valid = db.scalars(
        select(Document.id).where(Document.owner_id == item.owner_id, Document.id.in_(targets))
    )
    db.execute(
        delete(DocumentLink).where(
            DocumentLink.source_id == item.id,
            DocumentLink.owner_id == item.owner_id,
        )
    )
    db.add_all(
        DocumentLink(owner_id=item.owner_id, source_id=item.id, target_id=target)
        for target in valid
    )


def create(db: Session, owner: UUID, data: DocumentCreate) -> Document:
    if data.folder_id is not None:
        knowledge.folder(db, owner, data.folder_id)
    item = Document(owner_id=owner, **data.model_dump(exclude={"tag_ids"}))
    db.add(item)
    db.flush()
    update_tags(db, item, data.tag_ids)
    save_snapshot(db, item)
    return item


def commit_detail(db: Session, item: Document) -> DocumentOut:
    # Resolve tags while the owner lock is held. A failed lookup must abort the write.
    result = knowledge.detail(db, item)
    db.commit()
    return result


def patch(db: Session, item: Document, data: DocumentPatch) -> DocumentOut:
    check_revision(item, data.expected_revision)
    changes = data.model_dump(exclude_unset=True, exclude={"expected_revision"})
    if changes.get("folder_id") is not None:
        knowledge.folder(db, item.owner_id, data.folder_id)
    chosen_tags = changes.pop("tag_ids", None)
    if chosen_tags is not None:
        update_tags(db, item, chosen_tags)
    changes = {key: value for key, value in changes.items() if getattr(item, key) != value}
    if changes or chosen_tags is not None:
        item.revision += 1
    for key, value in changes.items():
        setattr(item, key, value)
    if {"title", "body"} & changes.keys():
        item.updated_at = now()
        save_snapshot(db, item)
    return commit_detail(db, item)


def version(db: Session, item: Document, revision: int) -> Version:
    value = db.scalar(
        select(Version).where(
            Version.document_id == item.id,
            Version.owner_id == item.owner_id,
            Version.revision == revision,
        )
    )
    if value is None:
        raise missing()
    return value


def links(db: Session, item: Document) -> Links:
    visible = (Document.owner_id == item.owner_id, Document.deleted_at.is_(None))
    outbound = db.scalars(
        select(Document)
        .join(DocumentLink, DocumentLink.target_id == Document.id)
        .where(*visible, DocumentLink.owner_id == item.owner_id, DocumentLink.source_id == item.id)
        .order_by(Document.title)
    )
    inbound = db.scalars(
        select(Document)
        .join(DocumentLink, DocumentLink.source_id == Document.id)
        .where(*visible, DocumentLink.owner_id == item.owner_id, DocumentLink.target_id == item.id)
        .order_by(Document.title)
    )
    return Links(
        inbound=[Reference.model_validate(row) for row in inbound],
        outbound=[Reference.model_validate(row) for row in outbound],
    )


def graph(db: Session, owner: UUID, limit: int) -> Graph:
    adjacent = aliased(DocumentLink)
    linked = exists(
        select(adjacent.source_id).where(
            adjacent.owner_id == owner,
            (adjacent.source_id == Document.id) | (adjacent.target_id == Document.id),
        )
    )
    rows = db.execute(
        select(Document.id, Document.title)
        .where(
            Document.owner_id == owner,
            Document.deleted_at.is_(None),
        )
        .order_by(linked.desc(), Document.updated_at.desc(), Document.id)
        .limit(limit + 1)
    ).all()
    nodes = [Reference(id=item.id, title=item.title) for item in rows[:limit]]
    ids = [node.id for node in nodes]
    edges = db.execute(
        select(DocumentLink.source_id, DocumentLink.target_id)
        .where(
            DocumentLink.owner_id == owner,
            DocumentLink.source_id.in_(ids),
            DocumentLink.target_id.in_(ids),
        )
        .order_by(DocumentLink.source_id, DocumentLink.target_id)
        .limit(4001)
    ).all()
    return Graph(
        nodes=nodes,
        edges=[Edge(source=edge.source_id, target=edge.target_id) for edge in edges[:4000]],
        truncated=len(rows) > limit or len(edges) > 4000,
    )
