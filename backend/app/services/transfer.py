import json
from collections.abc import Iterator
from pathlib import PurePosixPath
from tempfile import TemporaryFile
from typing import BinaryIO
from uuid import UUID
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import UploadFile
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, undefer

from app.core.db import get_engine
from app.core.errors import Problem
from app.models.knowledge import Attachment, Document, DocumentLink, Folder, Tag
from app.repositories import knowledge
from app.schemas.knowledge import DocumentCreate, DocumentOut, DocumentSummary, FolderOut, TagOut
from app.services import documents, storage

IMPORT_FILE_BYTES = 2_400_000


def import_markdown(
    db: Session,
    owner: UUID,
    files: list[UploadFile],
    folder_id: UUID | None,
) -> list[DocumentOut]:
    if not 1 <= len(files) <= 25:
        raise Problem(422, "invalid_import_count", "每次请选择 1 至 25 个 Markdown 文件")
    payloads = []
    for file in files:
        name = PurePosixPath(storage.safe_filename(file.filename or ""))
        if name.suffix.lower() not in {".md", ".markdown"}:
            raise Problem(415, "invalid_markdown", "请选择 .md 或 .markdown 文件")
        data = file.file.read(IMPORT_FILE_BYTES + 1)
        if len(data) > IMPORT_FILE_BYTES:
            raise Problem(413, "file_too_large", "Markdown 文件超过导入大小限制")
        try:
            payloads.append(
                DocumentCreate(
                    title=name.stem,
                    body=data.decode("utf-8-sig"),
                    folder_id=folder_id,
                )
            )
        except (UnicodeError, ValidationError) as error:
            raise Problem(422, "invalid_markdown", "请检查文件名、UTF-8 编码和内容长度") from error
    # Markdown imports have no tags. Prepare the whole response before committing.
    items = [DocumentOut.model_validate(documents.create(db, owner, data)) for data in payloads]
    db.commit()
    return items


def export_knowledge(owner: UUID) -> BinaryIO:
    archive_file = TemporaryFile()
    try:
        # Keep the manifest, Markdown and attachments on the same database snapshot.
        engine = get_engine().execution_options(isolation_level="REPEATABLE READ")
        with Session(engine) as db, ZipFile(archive_file, "w", compression=ZIP_DEFLATED) as archive:
            folders = db.scalars(select(Folder).where(Folder.owner_id == owner)).all()
            tags = db.scalars(select(Tag).where(Tag.owner_id == owner)).all()
            tag_map = knowledge.document_tags(
                db,
                owner,
                list(
                    db.scalars(
                        select(Document.id).where(Document.owner_id == owner),
                    )
                ),
            )
            edge_rows = db.execute(
                select(DocumentLink.source_id, DocumentLink.target_id).where(
                    DocumentLink.owner_id == owner
                )
            )
            manifest = {
                "format": "knowledge-lab-export-v1",
                "folders": [
                    FolderOut.model_validate(row).model_dump(mode="json") for row in folders
                ],
                "tags": [TagOut.model_validate(row).model_dump(mode="json") for row in tags],
                "links": [
                    {"source": str(source), "target": str(target)} for source, target in edge_rows
                ],
                "documents": [],
                "attachments": [],
            }
            for item in db.scalars(
                select(Document).where(Document.owner_id == owner).execution_options(yield_per=8)
            ):
                path = f"documents/{item.id}.md"
                archive.writestr(path, item.body)
                summary = DocumentSummary.model_validate(item).model_dump(mode="json")
                summary.pop("snippet")
                summary["tag_ids"] = [str(value) for value in tag_map[item.id]]
                manifest["documents"].append({**summary, "path": path})
            for file in db.scalars(
                select(Attachment)
                .options(undefer(Attachment.content))
                .where(Attachment.owner_id == owner)
                .execution_options(yield_per=1)
            ):
                extension = PurePosixPath(file.name).suffix.lower()
                path = f"attachments/{file.id}{extension}"
                archive.writestr(path, file.content)
                manifest["attachments"].append(
                    {
                        "id": str(file.id),
                        "document_id": str(file.document_id),
                        "name": file.name,
                        "mime": file.mime,
                        "size": file.size,
                        "path": path,
                    }
                )
            archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        archive_file.seek(0)
        return archive_file
    except BaseException:
        archive_file.close()
        raise


def chunks(file: BinaryIO) -> Iterator[bytes]:
    while data := file.read(64 * 1024):
        yield data
