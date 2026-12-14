from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Response, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import undefer

from app.api.deps import Config, CurrentUser, Db
from app.core.errors import Problem, missing
from app.models.knowledge import Attachment
from app.rag import indexing
from app.repositories import knowledge
from app.schemas.knowledge import AttachmentOut
from app.services import storage

router = APIRouter(tags=["attachments"])


@router.get("/documents/{document_id}/attachments", response_model=list[AttachmentOut])
def list_attachments(document_id: UUID, db: Db, user: CurrentUser):
    knowledge.document(db, user.id, document_id)
    return db.scalars(
        select(Attachment)
        .where(
            Attachment.document_id == document_id,
            Attachment.owner_id == user.id,
        )
        .order_by(Attachment.created_at, Attachment.id)
    ).all()


@router.post("/documents/{document_id}/attachments", status_code=201, response_model=AttachmentOut)
def upload(document_id: UUID, file: UploadFile, db: Db, user: CurrentUser, config: Config):
    item = knowledge.document(db, user.id, document_id, visible=True)
    limit = config.kl_upload_max_bytes
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise Problem(413, "file_too_large", "文件超过上传大小限制")
    return storage.save(db, item, file.filename or "", data, config.kl_storage_max_bytes)


def owned_attachment(
    db: Db, user: CurrentUser, attachment_id: UUID, *, with_content: bool = False
) -> Attachment:
    query = select(Attachment).where(
        Attachment.owner_id == user.id,
        Attachment.id == attachment_id,
    )
    if with_content:
        # Fetch the bytes in the same snapshot as the ownership check.
        query = query.options(undefer(Attachment.content))
    item = db.scalar(query)
    if item is None:
        raise missing()
    return item


@router.get("/attachments/{attachment_id}")
def download(attachment_id: UUID, db: Db, user: CurrentUser, inline: bool = False):
    item = owned_attachment(db, user, attachment_id, with_content=True)
    disposition = "inline" if inline and item.mime.startswith("image/") else "attachment"
    return Response(
        item.content,
        media_type=item.mime,
        headers={
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(item.name, safe='')}",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )


@router.delete("/attachments/{attachment_id}", status_code=204)
def delete_attachment(attachment_id: UUID, db: Db, user: CurrentUser):
    item = owned_attachment(db, user, attachment_id)
    document = knowledge.document(db, user.id, item.document_id, visible=True)
    if not item.mime.startswith("image/"):
        indexing.changed(db, document, removed=True)
    db.delete(item)
    db.commit()
    return Response(status_code=204)
