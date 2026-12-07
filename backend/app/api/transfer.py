from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Form, Response, UploadFile
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask

from app.api.deps import CurrentUser, Db
from app.repositories import knowledge
from app.schemas.knowledge import DocumentOut
from app.services import transfer

router = APIRouter(tags=["transfer"])


@router.post("/import/markdown", status_code=201, response_model=list[DocumentOut])
def import_markdown(
    files: list[UploadFile],
    db: Db,
    user: CurrentUser,
    folder_id: Annotated[UUID | None, Form()] = None,
):
    items = transfer.import_markdown(db, user.id, files, folder_id)
    return [knowledge.detail(db, item) for item in items]


@router.get("/documents/{document_id}/markdown")
def export_document(document_id: UUID, db: Db, user: CurrentUser):
    item = knowledge.document(db, user.id, document_id)
    filename = quote(f"{item.title}.md", safe="")
    return Response(
        item.body,
        media_type="text/markdown",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{filename}",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )


@router.get("/export/knowledge")
def export_knowledge(user: CurrentUser):
    file = transfer.export_knowledge(user.id)
    length = file.seek(0, 2)
    file.seek(0)
    return StreamingResponse(
        transfer.chunks(file),
        media_type="application/zip",
        headers={
            "Content-Disposition": 'attachment; filename="knowledge-lab.zip"',
            "Content-Length": str(length),
        },
        background=BackgroundTask(file.close),
    )
