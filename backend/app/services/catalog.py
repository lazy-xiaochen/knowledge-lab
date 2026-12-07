from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.errors import conflict
from app.models.knowledge import Document, Folder, Tag
from app.repositories import knowledge
from app.schemas.knowledge import FolderInput, TagInput


def save_folder(db: Session, owner: UUID, data: FolderInput, item: Folder | None) -> Folder:
    folders = {f.id: f for f in db.scalars(select(Folder).where(Folder.owner_id == owner))}
    if data.parent_id is not None and data.parent_id not in folders:
        knowledge.folder(db, owner, data.parent_id)
    if any(
        f.parent_id == data.parent_id and f.name == data.name and f is not item
        for f in folders.values()
    ):
        raise conflict("目标目录下已有同名文件夹", "folder_name_taken")
    if item is None:
        item = Folder(owner_id=owner, name=data.name, parent_id=data.parent_id)
        db.add(item)
    else:
        ancestor = data.parent_id
        while ancestor is not None:
            if ancestor == item.id:
                raise conflict("不能将文件夹移入自己或子文件夹", "folder_cycle")
            ancestor = folders[ancestor].parent_id
        item.name = data.name
        item.parent_id = data.parent_id
    db.commit()
    return item


def remove_folder(db: Session, owner: UUID, item: Folder) -> None:
    child = db.scalar(
        select(Folder.id)
        .where(
            Folder.owner_id == owner,
            Folder.parent_id == item.id,
        )
        .limit(1)
    )
    if child is not None:
        raise conflict("请先移动或删除子文件夹", "folder_has_children")
    db.execute(
        update(Document)
        .where(Document.owner_id == owner, Document.folder_id == item.id)
        .values(folder_id=item.parent_id, revision=Document.revision + 1)
    )
    db.delete(item)
    db.commit()


def save_tag(db: Session, owner: UUID, data: TagInput, item: Tag | None) -> Tag:
    existing = db.scalar(select(Tag).where(Tag.owner_id == owner, Tag.name == data.name))
    if existing is not None and existing is not item:
        raise conflict("已有同名标签", "tag_name_taken")
    if item is None:
        item = Tag(owner_id=owner, name=data.name)
        db.add(item)
    else:
        item.name = data.name
    db.commit()
    return item
