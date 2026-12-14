"""RRF over account-filtered lexical and exact cosine nearest neighbours."""

import heapq
import math
import re
from typing import Any
from uuid import UUID

from sqlalchemy import Float, and_, cast, func, literal, literal_column, select, text
from sqlalchemy.orm import Session
from sqlalchemy.types import UserDefinedType

from app.core.config import Settings
from app.core.db import get_engine
from app.core.errors import conflict
from app.models.knowledge import Document, DocumentTag
from app.models.rag import Chunk, Source, Vector
from app.rag import provider
from app.rag.indexing import tokens
from app.schemas.rag import Scope

JOIN_SOURCE = and_(Source.document_id == Document.id, Source.owner_id == Document.owner_id)
STOP = set(
    "什么 时候 哪些 如何 怎么 是否 可以 需要 多少 为什么 这个 那个 请问 告诉 关于 根据 对于 的是 时间 地点 们的 有哪 是什 我的 the is a of to and what when how are in".split()
)


def scope_conditions(owner: UUID, scope: Scope):
    conditions = [Document.owner_id == owner, Document.deleted_at.is_(None)]
    if scope.document:
        conditions.append(Document.id == scope.document)
    if scope.folder:
        conditions.append(Document.folder_id == scope.folder)
    if scope.tag:
        conditions.append(
            select(DocumentTag.tag_id)
            .where(
                DocumentTag.owner_id == owner,
                DocumentTag.document_id == Document.id,
                DocumentTag.tag_id == scope.tag,
            )
            .exists()
        )
    return conditions


def base_query(owner, scope, cfg):
    return (
        select(Chunk.id)
        .select_from(Chunk)
        .join(Document, and_(Chunk.document_id == Document.id, Document.owner_id == Chunk.owner_id))
        .join(Source, JOIN_SOURCE)
        .where(
            Chunk.owner_id == owner,
            Source.status == "ready",
            Source.profile == provider.profile(cfg),
            *scope_conditions(owner, scope),
        )
    )


def keywords(db, base, question, limit):
    words = list(dict.fromkeys(w for w in tokens(question) if w not in STOP))[:64]
    if not words:
        return []
    query = func.to_tsquery(literal_column("'simple'"), " | ".join(words))
    rank = func.ts_rank(Chunk.terms, query)
    rows = db.execute(
        base.add_columns(Chunk.body, Chunk.section, Chunk.filename, Document.title)
        .where(Chunk.terms.op("@@")(query))
        .order_by(rank.desc(), Chunk.id)
        .limit(limit * 4)
    )
    scored = []
    for cid, body, section, name, title in rows:
        content = f"{title} {name or ''} {section} {body}".casefold()
        hits = [w for w in words if w in content]
        exact = question.casefold() in content
        if hits and (
            exact
            or len(hits) >= min(2, len(words))
            or any(len(w) >= 3 or w.isdigit() for w in hits)
        ):
            score = 4 * exact + sum(
                1 + 0.4 * (w in title.casefold()) + 0.1 * min(3, content.count(w)) for w in hits
            )
            scored.append((score, cid))
    return [cid for _, cid in sorted(scored, reverse=True)[:limit]]


class PgVector(UserDefinedType):
    cache_ok = True

    def get_col_spec(self, **kwargs):
        return "vector"


def semantic(db, base, query, cfg, limit):
    sizes = set(db.scalars(base.with_only_columns(Source.dimension).distinct()))
    if sizes and sizes != {len(query)}:
        raise conflict("向量维度已变化，请重建对应索引")
    stmt = base.join(
        Vector, and_(Chunk.fingerprint == Vector.fingerprint, Vector.owner_id == Chunk.owner_id)
    )
    if db.scalar(
        text(
            "SELECT EXISTS (SELECT FROM pg_extension WHERE extname='vector' AND to_regtype('vector') IS NOT NULL)"
        )
    ):
        distance = cast(Vector.embedding, PgVector).op("<=>", return_type=Float)(
            cast(literal(str(query)), PgVector)
        )
        return list(
            db.scalars(
                stmt.where(distance <= 1 - cfg.kl_similarity)
                .order_by(distance, Chunk.id)
                .limit(limit)
            )
        )
    # Unmodified PostgreSQL installs: stream normalized arrays rather than loading the corpus.
    rows = db.execute(stmt.add_columns(Vector.embedding).execution_options(yield_per=128))
    scored = ((math.sumprod(vector, query), cid) for cid, vector in rows)
    return [cid for score, cid in heapq.nlargest(limit, scored) if score >= cfg.kl_similarity]


def retrieve(
    cfg: Settings, owner: UUID, scope: Scope, question: str, mode: str
) -> list[dict[str, Any]]:
    if mode == "vector" and not cfg.kl_embed_model:
        raise conflict("尚未配置 Embedding 模型")
    if mode == "rerank" and not cfg.kl_rerank_model:
        raise conflict("尚未配置重排序模型")
    base = base_query(owner, scope, cfg)
    limit = cfg.kl_top_k * 4
    with Session(get_engine()) as db:
        if db.scalar(base.limit(1)) is None:
            return []
    vector = (
        provider.embed(cfg, [question])[0] if cfg.kl_embed_model and mode != "keyword" else None
    )
    with Session(get_engine()) as db:
        lexical = keywords(db, base, question, limit) if mode != "vector" else []
        dense = semantic(db, base, vector, cfg, limit) if vector else []
        scores = {}
        for group in [lexical, dense]:
            for index, cid in enumerate(group):
                scores[cid] = scores.get(cid, 0) + 1 / (30 + index)
        if not scores:
            return []
        result = {}
        rows = db.execute(
            base.add_columns(
                Chunk,
                Document.title,
                Document.revision,
                Source.url,
                Source.fetched_at,
                Source.fetched_hash,
            ).where(Chunk.id.in_(scores.keys()))
        )
        for cid, chunk, title, revision, url, fetched, fetched_hash in rows:
            result[cid] = dict(
                chunk=str(cid),
                document=str(chunk.document_id),
                title=title,
                revision=revision,
                section=chunk.section,
                page=chunk.page,
                position=chunk.position,
                filename=chunk.filename,
                attachment=str(chunk.attachment_id) if chunk.attachment_id else None,
                url=url if not chunk.filename and fetched_hash else None,
                fetched_at=fetched.isoformat() if fetched else None,
                text=chunk.body,
            )
    candidates = []
    signatures = []
    for cid in sorted(result, key=scores.get, reverse=True):
        item = result[cid]
        normalized = re.sub(r"\s+", "", item["text"].casefold())
        grams = {normalized[i : i + 5] for i in range(max(1, len(normalized) - 4))}
        if any(len(grams & other) / len(grams | other) > 0.82 for other in signatures):
            continue
        signatures.append(grams)
        candidates.append(item)
        if len(candidates) >= min(32, limit):
            break
    if mode == "rerank" and candidates:
        order = provider.rerank(
            cfg, question, [item["title"] + "\n" + item["text"] for item in candidates]
        )
        candidates = [candidates[i] for i in order]
    context = []
    remaining = cfg.kl_context_chars
    for item in candidates:
        if len(context) >= cfg.kl_top_k:
            break
        remaining -= len(item["title"]) + len(item["section"]) + 32
        if remaining < 80:
            break
        item["text"] = item["text"][:remaining]
        remaining -= len(item["text"])
        context.append(item)
    return context
