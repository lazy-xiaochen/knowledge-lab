from uuid import UUID

from fastapi import APIRouter, Response
from sqlalchemy import select, update

from app.api.deps import CurrentUser, Db
from app.models.knowledge import Document, DocumentTag, Folder, Tag
from app.repositories import knowledge
from app.schemas.knowledge import FolderInput, FolderOut, TagInput, TagOut
from app.services import catalog

router = APIRouter(tags=["catalog"])


@router.get("/folders", response_model=list[FolderOut])
def folders(db: Db, user: CurrentUser):
    return db.scalars(
        select(Folder).where(Folder.owner_id == user.id).order_by(Folder.name, Folder.id)
    ).all()


@router.post("/folders", status_code=201, response_model=FolderOut)
def create_folder(payload: FolderInput, db: Db, user: CurrentUser):
    return catalog.save_folder(db, user.id, payload, None)


@router.put("/folders/{folder_id}", response_model=FolderOut)
def update_folder(folder_id: UUID, payload: FolderInput, db: Db, user: CurrentUser):
    return catalog.save_folder(db, user.id, payload, knowledge.folder(db, user.id, folder_id))


@router.delete("/folders/{folder_id}", status_code=204)
def delete_folder(folder_id: UUID, db: Db, user: CurrentUser):
    catalog.remove_folder(db, user.id, knowledge.folder(db, user.id, folder_id))
    return Response(status_code=204)


@router.get("/tags", response_model=list[TagOut])
def tags(db: Db, user: CurrentUser):
    return db.scalars(select(Tag).where(Tag.owner_id == user.id).order_by(Tag.name, Tag.id)).all()


@router.post("/tags", status_code=201, response_model=TagOut)
def create_tag(payload: TagInput, db: Db, user: CurrentUser):
    return catalog.save_tag(db, user.id, payload, None)


@router.put("/tags/{tag_id}", response_model=TagOut)
def update_tag(tag_id: UUID, payload: TagInput, db: Db, user: CurrentUser):
    return catalog.save_tag(db, user.id, payload, knowledge.tag(db, user.id, tag_id))


@router.delete("/tags/{tag_id}", status_code=204)
def delete_tag(tag_id: UUID, db: Db, user: CurrentUser):
    item = knowledge.tag(db, user.id, tag_id)
    assigned = select(DocumentTag.document_id).where(
        DocumentTag.owner_id == user.id,
        DocumentTag.tag_id == tag_id,
    )
    db.execute(
        update(Document)
        .where(Document.owner_id == user.id, Document.id.in_(assigned))
        .values(revision=Document.revision + 1)
    )
    db.delete(item)
    db.commit()
    return Response(status_code=204)
