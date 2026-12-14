"""Database-backed queue. No user lock, transaction or connection spans model I/O."""

import logging
import re
import threading
from datetime import timedelta
from itertools import batched
from uuid import UUID, uuid4

from sqlalchemy import bindparam, delete, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, undefer

from app.core.config import Settings
from app.core.db import get_engine
from app.core.errors import Problem
from app.models.accounts import User
from app.models.base import now
from app.models.knowledge import Attachment, Document
from app.models.rag import Chunk, Source, Vector
from app.rag import extract, provider
from app.services.accounts import digest

log = logging.getLogger("uvicorn.error")
LEASE = timedelta(minutes=6)
MAX_CHUNKS = 5000


def tokens(text: str):
    for word in re.findall(r"[\u3400-\u9fff]+|[^\W_一-鿿]+", text.casefold()):
        if "\u3400" <= word[0] <= "\u9fff":
            if len(word) == 1:
                yield word
            for i in range(len(word) - 1):
                yield word[i : i + 2]
        else:
            yield word[:80]


def split(text: str, cfg: Settings):
    from langchain_text_splitters import RecursiveCharacterTextSplitter

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=cfg.kl_chunk_size,
        chunk_overlap=cfg.kl_chunk_overlap,
        separators=["\n\n", "\n", "。", "！", "？", ". ", "；", "，", " ", ""],
        keep_separator="end",
        strip_whitespace=True,
    )
    stack = {}
    lines = []
    fence = False
    for line in text.splitlines():
        if line.startswith(("\x60\x60\x60", "~~~")):
            fence = not fence
        heading = None if fence else re.match(r"^(#{1,6})\s+(.*)", line)
        if heading:
            for part in splitter.split_text("\n".join(lines)):
                yield " / ".join(stack.values())[:400], part
            depth = len(heading[1])
            stack = {i: h for i, h in stack.items() if i < depth}
            stack[depth] = heading[2][:120]
            lines = []
        lines.append(line)
    for part in splitter.split_text("\n".join(lines)):
        yield " / ".join(stack.values())[:400], part


def cleanup(db: Session, owner: UUID):
    referenced = select(Chunk.id).where(
        Chunk.owner_id == Vector.owner_id, Chunk.fingerprint == Vector.fingerprint
    )
    db.execute(delete(Vector).where(Vector.owner_id == owner, ~referenced.exists()))


def clear(db: Session, source: Source, status: str):
    db.execute(
        delete(Chunk).where(
            Chunk.owner_id == source.owner_id, Chunk.document_id == source.document_id
        )
    )
    cleanup(db, source.owner_id)
    source.count = source.progress = source.dimension = 0
    source.status = status
    source.error = source.due = source.lease = None


def queue(source: Source, delay=0):
    source.status = "pending"
    source.progress = source.attempts = 0
    source.error = source.lease = None
    source.due = now() + timedelta(seconds=delay)


def changed(db: Session, item: Document, *, removed=False):
    source = db.get(Source, (item.id, item.owner_id), with_for_update=True)
    if source and source.url and source.fetched_hash and source.fetched_hash != digest(item.body):
        # A locally edited page is a note. Do not attribute new claims to the original site.
        source.fetched_hash = None
    if not source or source.status == "off":
        return
    if item.deleted_at:
        clear(db, source, "trashed")
    else:
        if removed:
            clear(db, source, "pending")
        queue(source, 3)


def renew(owner, doc, lease, progress):
    with Session(get_engine()) as db:
        row = db.execute(
            update(Source)
            .where(Source.document_id == doc, Source.owner_id == owner, Source.lease == lease)
            .values(progress=progress, due=now() + LEASE)
        )
        db.commit()
        if not row.rowcount:
            raise Problem(409, "obsolete", "索引任务已被替换")


def build(cfg, owner, doc, lease, force):
    with Session(get_engine()) as db:
        title, body = db.execute(
            select(Document.title, Document.body).where(
                Document.id == doc, Document.owner_id == owner, Document.deleted_at.is_(None)
            )
        ).one()
        files = db.execute(
            select(Attachment.id, Attachment.size)
            .where(
                Attachment.owner_id == owner,
                Attachment.document_id == doc,
                ~Attachment.mime.startswith("image/"),
            )
            .order_by(Attachment.id)
        ).all()
    if len(files) > 64 or sum(size for _, size in files) > 64 * 1024**2:
        raise extract.invalid("每篇文档最多索引 64 个文本附件，合计不超过 64 MB")
    rows = []
    texts = {}
    seen = set()
    warnings = []

    def add(text, attachment=None, filename=None, page=None):
        if len(text) > 1_200_000:
            raise extract.invalid("单个来源过长，请拆分")
        for section, part in split(text, cfg):
            if len(rows) >= MAX_CHUNKS:
                raise extract.invalid("文本块超过 5000，请拆分文档")
            label = filename or title
            content = f"{label}\n{section}\n{part}"
            key = digest(content)
            if (attachment, page, key) in seen:
                continue
            seen.add((attachment, page, key))
            fingerprint = None
            if cfg.kl_embed_model:
                fingerprint = digest(provider.profile(cfg) + key)
                texts[fingerprint] = content
            rows.append(
                dict(
                    document_id=doc,
                    owner_id=owner,
                    position=len(rows) + 1,
                    body=part,
                    section=section,
                    attachment_id=attachment,
                    filename=filename,
                    page=page,
                    fingerprint=fingerprint,
                    words=" ".join(tokens(title + " " + content)),
                )
            )

    add(body)
    for index, (aid, _) in enumerate(files):
        renew(owner, doc, lease, 2 + int(18 * index / len(files)))
        with Session(get_engine()) as db:
            file = db.scalar(
                select(Attachment)
                .options(undefer(Attachment.content))
                .where(
                    Attachment.id == aid,
                    Attachment.document_id == doc,
                    Attachment.owner_id == owner,
                )
            )
        if not file:
            raise Problem(409, "obsolete", "附件已变更")
        try:
            pages = extract.pages(file.name, file.content)
        except Problem as exc:
            if exc.status >= 500:
                raise
            warnings.append(file.name + " · " + exc.message)
            continue
        empty = sum(not text.strip() for _, text in pages)
        if empty:
            warnings.append(f"{file.name} · {empty} 页未提取到文字，可能需要 OCR")
        for page, text in pages:
            if text.strip():
                add(text, aid, file.name, page)
    warning = "；".join(warnings)[:2000]
    if not rows:
        raise extract.invalid(warning or "文档为空或只有图片，请添加正文或可解析的附件")
    vectors = {}
    dimension = 0
    if texts:
        with Session(get_engine()) as db:
            known = (
                {}
                if force
                else dict(
                    db.execute(
                        select(Vector.fingerprint, func.cardinality(Vector.embedding)).where(
                            Vector.owner_id == owner, Vector.fingerprint.in_(texts.keys())
                        )
                    ).all()
                )
            )
        sizes = set(known.values())
        todo = [key for key in texts if key not in known]
        for n, batch in enumerate(batched(todo, 16)):
            renew(owner, doc, lease, 20 + int(75 * n * 16 / len(todo)))
            values = provider.embed(cfg, [texts[key] for key in batch])
            sizes.add(len(values[0]))
            vectors.update(zip(batch, values, strict=True))
        if len(sizes) != 1:
            raise extract.invalid("Embedding 维度变化，请重新索引")
        dimension = sizes.pop()
    with Session(get_engine()) as db:
        db.scalar(select(User.id).where(User.id == owner).with_for_update())
        source = db.get(Source, (doc, owner), with_for_update=True)
        if not source or source.lease != lease:
            return
        db.execute(delete(Chunk).where(Chunk.owner_id == owner, Chunk.document_id == doc))
        if vectors:
            stmt = pg_insert(Vector)
            db.execute(
                stmt.on_conflict_do_update(
                    index_elements=["owner_id", "fingerprint"],
                    set_={"embedding": stmt.excluded.embedding},
                ),
                [dict(owner_id=owner, fingerprint=k, embedding=v) for k, v in vectors.items()],
            )
        db.execute(
            insert(Chunk.__table__).values(terms=func.to_tsvector("simple", bindparam("words"))),
            rows,
        )
        cleanup(db, owner)
        source.status = "ready"
        source.count = len(rows)
        source.indexed_at = now()
        source.progress = 100
        source.dimension = dimension
        source.error = warning or None
        source.lease = source.due = None
        db.commit()


def run_one(cfg: Settings) -> bool:
    with Session(get_engine(), expire_on_commit=False) as db:
        source = db.scalar(
            select(Source)
            .where(Source.status.in_(["pending", "running"]), Source.due <= now())
            .order_by(Source.due)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if not source:
            return False
        if source.profile != provider.profile(cfg):
            source.status = "stale"
            source.error = "模型或分块参数已更换，请确认配置并重建索引"
            db.commit()
            return True
        source.status = "running"
        source.attempts += 1
        lease = source.lease = uuid4()
        source.due = now() + LEASE
        owner, doc = source.owner_id, source.document_id
        force = source.indexed_at is None and source.count > 0
        db.commit()
    try:
        build(cfg, owner, doc, lease, force)
    except Exception as exc:
        if not isinstance(exc, Problem):
            log.error("index failed kind=%s", type(exc).__name__)
        with Session(get_engine()) as db:
            source = db.get(Source, (doc, owner), with_for_update=True)
            if source and source.lease == lease:
                source.error = (
                    exc.message if isinstance(exc, Problem) else "索引失败，请检查文件并重试"
                )
                retry = source.attempts < 3 and (not isinstance(exc, Problem) or exc.status >= 500)
                source.status = "pending" if retry else "failed"
                source.due = now() + timedelta(seconds=5 * source.attempts) if retry else None
                source.lease = None
                db.commit()
    return True


def worker(cfg: Settings, stop: threading.Event):
    while not stop.is_set():
        try:
            if run_one(cfg):
                continue
        except Exception as exc:
            log.error("index worker unavailable kind=%s", type(exc).__name__)
        stop.wait(1.5)
