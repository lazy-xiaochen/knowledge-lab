from io import BytesIO
from pathlib import PurePosixPath

from PIL import Image, UnidentifiedImageError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import Problem, conflict
from app.models.knowledge import Attachment, Document
from app.rag import extract, indexing

IMAGE_TYPES = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp", "GIF": "image/gif"}
IMAGE_EXTENSIONS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP", ".gif": "GIF"}


def safe_filename(name: str) -> str:
    if (
        not name
        or len(name) > 128
        or name in {".", ".."}
        or any(char in '<>:"/\\|?*' or ord(char) < 32 or ord(char) == 127 for char in name)
    ):
        raise Problem(422, "filename_invalid", "文件名包含非法字符或过长")
    return name


def file_type(name: str, data: bytes) -> str:
    extension = PurePosixPath(name).suffix.lower()
    if not data:
        raise Problem(422, "empty_file", "无法上传空文件")
    if extension in IMAGE_EXTENSIONS:
        try:
            with Image.open(BytesIO(data), formats=[IMAGE_EXTENSIONS[extension]]) as image:
                if image.width * image.height > 20_000_000:
                    raise ValueError("pixel limit")
                image.verify()
                return IMAGE_TYPES[image.format]
        except (
            UnidentifiedImageError,
            OSError,
            SyntaxError,
            ValueError,
            Image.DecompressionBombError,
        ) as error:
            raise Problem(415, "invalid_image", "图片损坏、格式不符或尺寸过大") from error
    if extension == ".pdf" and data[:5] == b"%PDF-" and data.rstrip().endswith(b"%%EOF"):
        return "application/pdf"
    if extension == ".docx":
        extract.docx(data)
        return "application/octet-stream"
    if extension in {".html", ".htm"}:
        extract.html_text(data)
        return "text/plain"
    if extension in {".md", ".markdown", ".txt", ".csv", ".log"}:
        try:
            content = data.decode("utf-8-sig")
            if any(ord(char) < 32 and char not in "\n\r\t" for char in content):
                raise UnicodeError("binary control characters")
        except UnicodeError as error:
            raise Problem(415, "invalid_text", "文本文档必须使用 UTF-8 编码") from error
        return "text/plain"
    raise Problem(
        415, "file_type_denied", "仅支持 PNG、JPEG、WebP、GIF、PDF、DOCX、HTML 和 UTF-8 文本"
    )


def save(db: Session, item: Document, filename: str, data: bytes, quota: int) -> Attachment:
    name = safe_filename(filename)
    mime = file_type(name, data)
    used = db.scalar(
        select(func.coalesce(func.sum(Attachment.size), 0)).where(
            Attachment.owner_id == item.owner_id,
        )
    )
    if used + len(data) > quota:
        raise conflict("已超过账户附件存储额度", "storage_quota")
    result = Attachment(
        owner_id=item.owner_id,
        document_id=item.id,
        name=name,
        mime=mime,
        size=len(data),
        content=data,
    )
    db.add(result)
    if not mime.startswith("image/"):
        indexing.changed(db, item)
    db.commit()
    return result
