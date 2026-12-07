from uuid import UUID

from sqlalchemy import Integer, String, case, func, literal, select
from sqlalchemy.orm import Session, defer

from app.core.errors import missing
from app.models.knowledge import Document, DocumentTag, Folder, Tag
from app.schemas.knowledge import DocumentOut, DocumentPage, DocumentSummary, Scope, Sort


def folder(db: Session, owner: UUID, item_id: UUID) -> Folder:
    item = db.scalar(select(Folder).where(Folder.owner_id == owner, Folder.id == item_id))
    if item is None:
        raise missing()
    return item


def tag(db: Session, owner: UUID, item_id: UUID) -> Tag:
    item = db.scalar(select(Tag).where(Tag.owner_id == owner, Tag.id == item_id))
    if item is None:
        raise missing()
    return item


def document(db: Session, owner: UUID, item_id: UUID, *, visible: bool = False) -> Document:
    query = select(Document).where(Document.owner_id == owner, Document.id == item_id)
    if visible:
        query = query.where(Document.deleted_at.is_(None))
    item = db.scalar(query)
    if item is None:
        raise missing()
    return item


def document_tags(db: Session, owner: UUID, ids: list[UUID]) -> dict[UUID, list[UUID]]:
    result: dict[UUID, list[UUID]] = {item_id: [] for item_id in ids}
    if ids:
        rows = db.execute(
            select(DocumentTag.document_id, DocumentTag.tag_id)
            .where(
                DocumentTag.owner_id == owner,
                DocumentTag.document_id.in_(ids),
            )
            .order_by(DocumentTag.tag_id)
        )
        for item_id, tag_id in rows:
            result[item_id].append(tag_id)
    return result


def detail(db: Session, item: Document) -> DocumentOut:
    payload = DocumentOut.model_validate(item)
    payload.tag_ids = document_tags(db, item.owner_id, [item.id])[item.id]
    return payload


def list_documents(
    db: Session,
    owner: UUID,
    scope: Scope,
    folder_filter: str | None,
    tags: list[UUID],
    keywords: list[str],
    sort: Sort,
    page: int,
    page_size: int,
) -> DocumentPage:
    conditions = [Document.owner_id == owner]
    if scope == "trash":
        conditions.append(Document.deleted_at.is_not(None))
    else:
        conditions.append(Document.deleted_at.is_(None))
        conditions.append(Document.archived.is_(scope == "archived"))
    if scope == "favorite":
        conditions.append(Document.favorite.is_(True))
    if scope == "recent":
        conditions.append(Document.last_viewed_at.is_not(None))
    if folder_filter is not None:
        conditions.append(
            Document.folder_id.is_(None)
            if folder_filter == "root"
            else Document.folder_id == UUID(folder_filter)
        )
    for tag_id in set(tags):
        conditions.append(
            select(DocumentTag.document_id)
            .where(
                DocumentTag.owner_id == owner,
                DocumentTag.document_id == Document.id,
                DocumentTag.tag_id == tag_id,
            )
            .exists()
        )

    # Literal substring matching handles Chinese tokens and one-character queries.
    score = literal(0, Integer())
    positions = []
    for word in keywords:
        needle = word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        in_title = Document.title.ilike(f"%{needle}%", escape="\\")
        in_body = Document.body.ilike(f"%{needle}%", escape="\\")
        conditions.append(in_title | in_body)
        score = (
            score
            + case((func.lower(Document.title) == func.lower(word), 30), (in_title, 10), else_=0)
            + case((in_body, 1), else_=0)
        )
        positions.append(func.nullif(func.strpos(func.lower(Document.body), func.lower(word)), 0))

    position = func.coalesce(*positions, 1) if positions else 1
    start = func.greatest(position - 38, 1) if positions else 1
    snippet = (
        case((start > 1, "…"), else_="")
        + func.substr(Document.body, start, 180).cast(String)
        + case((func.char_length(Document.body) >= start + 180, "…"), else_="")
    ).cast(String)
    order = {
        "relevance": [score.desc(), Document.pinned.desc(), Document.updated_at.desc()],
        "edited": [Document.pinned.desc(), Document.updated_at.desc()],
        "created": [Document.pinned.desc(), Document.created_at.desc()],
        "viewed": [Document.last_viewed_at.desc().nulls_last()],
        "title": [Document.pinned.desc(), func.lower(Document.title)],
    }[sort]
    total = db.scalar(select(func.count()).select_from(Document).where(*conditions)) or 0
    rows = db.execute(
        select(Document, snippet)
        .options(defer(Document.body))
        .where(*conditions)
        .order_by(*order, Document.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    items = [
        DocumentSummary.model_validate(item).model_copy(update={"snippet": excerpt})
        for item, excerpt in rows
    ]
    tag_map = document_tags(db, owner, [item.id for item in items])
    for item in items:
        item.tag_ids = tag_map[item.id]
    return DocumentPage(items=items, total=total, page=page, page_size=page_size)
