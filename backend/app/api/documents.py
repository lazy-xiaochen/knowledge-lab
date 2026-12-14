from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import defer

from app.api.deps import CurrentUser, Db
from app.core.errors import Problem, conflict
from app.models.base import now
from app.models.knowledge import Version
from app.rag import indexing
from app.repositories import knowledge
from app.schemas.knowledge import (
    DocumentCreate,
    DocumentOut,
    DocumentPage,
    DocumentPatch,
    Graph,
    Links,
    Revision,
    Scope,
    Sort,
    VersionOut,
    VersionSummary,
)
from app.services import documents

router = APIRouter(tags=["documents"])


@router.get("/documents", response_model=DocumentPage)
def list_documents(
    db: Db,
    user: CurrentUser,
    q: Annotated[str, Query(max_length=120)] = "",
    scope: Scope = "active",
    folder: Annotated[str | None, Query(max_length=36)] = None,
    tag: Annotated[list[UUID] | None, Query(max_length=30)] = None,
    sort: Sort = "relevance",
    page: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 30,
):
    if "\0" in q:
        raise Problem(422, "invalid_query", "搜索词包含无效字符")
    if folder is not None and folder != "root":
        try:
            folder_id = UUID(folder)
        except ValueError:
            raise Problem(422, "invalid_folder", "文件夹标识无效") from None
        knowledge.folder(db, user.id, folder_id)
    words = list(dict.fromkeys(q.split()))
    if len(words) > 10:
        raise Problem(422, "invalid_query", "搜索最多接受 10 个关键词")
    return knowledge.list_documents(
        db, user.id, scope, folder, tag or [], words, sort, page, page_size
    )


@router.post("/documents", status_code=201, response_model=DocumentOut)
def create_document(payload: DocumentCreate, db: Db, user: CurrentUser):
    item = documents.create(db, user.id, payload)
    return documents.commit_detail(db, item)


@router.get("/documents/{document_id}", response_model=DocumentOut)
def document(document_id: UUID, db: Db, user: CurrentUser):
    return knowledge.detail(db, knowledge.document(db, user.id, document_id))


@router.patch("/documents/{document_id}", response_model=DocumentOut)
def patch_document(document_id: UUID, payload: DocumentPatch, db: Db, user: CurrentUser):
    item = knowledge.document(db, user.id, document_id, visible=True)
    return documents.patch(db, item, payload)


@router.post("/documents/{document_id}/visit", status_code=204)
def visit_document(document_id: UUID, db: Db, user: CurrentUser):
    item = knowledge.document(db, user.id, document_id, visible=True)
    item.last_viewed_at = now()
    db.commit()
    return Response(status_code=204)


@router.delete("/documents/{document_id}", status_code=204)
def trash_document(
    document_id: UUID, expected_revision: Annotated[int, Query(ge=1)], db: Db, user: CurrentUser
):
    item = knowledge.document(db, user.id, document_id, visible=True)
    documents.check_revision(item, expected_revision)
    item.deleted_at = now()
    item.revision += 1
    indexing.changed(db, item)
    db.commit()
    return Response(status_code=204)


@router.post("/documents/{document_id}/restore", response_model=DocumentOut)
def restore(document_id: UUID, payload: Revision, db: Db, user: CurrentUser):
    item = knowledge.document(db, user.id, document_id)
    documents.check_revision(item, payload.expected_revision)
    if item.deleted_at is not None:
        item.deleted_at = None
        item.revision += 1
        indexing.changed(db, item)
    return documents.commit_detail(db, item)


@router.delete("/documents/{document_id}/permanent", status_code=204)
def purge(
    document_id: UUID, expected_revision: Annotated[int, Query(ge=1)], db: Db, user: CurrentUser
):
    item = knowledge.document(db, user.id, document_id)
    documents.check_revision(item, expected_revision)
    if item.deleted_at is None:
        raise conflict("请先将文档移入回收站")
    db.delete(item)
    db.commit()
    return Response(status_code=204)


@router.get("/documents/{document_id}/versions", response_model=list[VersionSummary])
def versions(
    document_id: UUID,
    db: Db,
    user: CurrentUser,
    before: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
):
    item = knowledge.document(db, user.id, document_id)
    query = (
        select(Version)
        .options(defer(Version.body))
        .where(
            Version.owner_id == user.id,
            Version.document_id == item.id,
        )
    )
    if before is not None:
        query = query.where(Version.revision < before)
    return db.scalars(query.order_by(Version.revision.desc()).limit(limit)).all()


@router.get("/documents/{document_id}/versions/{revision}", response_model=VersionOut)
def version(document_id: UUID, revision: int, db: Db, user: CurrentUser):
    return documents.version(db, knowledge.document(db, user.id, document_id), revision)


@router.post("/documents/{document_id}/versions/{revision}/restore", response_model=DocumentOut)
def restore_version(document_id: UUID, revision: int, payload: Revision, db: Db, user: CurrentUser):
    item = knowledge.document(db, user.id, document_id, visible=True)
    documents.check_revision(item, payload.expected_revision)
    snapshot = documents.version(db, item, revision)
    item.revision += 1
    item.title = snapshot.title
    item.body = snapshot.body
    item.updated_at = now()
    documents.save_snapshot(db, item)
    return documents.commit_detail(db, item)


@router.get("/documents/{document_id}/links", response_model=Links)
def document_links(document_id: UUID, db: Db, user: CurrentUser):
    item = knowledge.document(db, user.id, document_id, visible=True)
    return documents.links(db, item)


@router.get("/graph", response_model=Graph)
def graph(db: Db, user: CurrentUser, limit: Annotated[int, Query(ge=1, le=400)] = 120):
    return documents.graph(db, user.id, limit)
