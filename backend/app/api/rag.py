import asyncio
import json
import logging
import threading
from datetime import timedelta
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, defer

from app.api.deps import Config, CurrentUser, Db, require_user
from app.core.db import get_engine
from app.core.errors import Problem, conflict, missing
from app.models.accounts import User
from app.models.base import now
from app.models.knowledge import Document
from app.models.rag import Chat, Chunk, Source, Turn
from app.rag import answer, extract, indexing, provider, search, web
from app.repositories import knowledge
from app.schemas.knowledge import DocumentCreate
from app.schemas.rag import DIRECT_MODES, Ask, CreateChat, IndexAction, Scope, WebImport
from app.services import documents
from app.services.accounts import digest, throttle

router = APIRouter(prefix="/ai", tags=["ai"])
log = logging.getLogger("uvicorn.error")


def limit(db, owner, kind, count):
    # throttle commits. Re-acquire the owner lock before subsequent mutations.
    throttle(db, {f"ai:{owner}:{kind}": count, f"ai:global:{kind}": count * 20})


def lock(db, owner):
    if not db.scalar(select(User.id).where(User.id == owner).with_for_update()):
        raise missing()


@router.get("/config")
def config(user: CurrentUser, cfg: Config):
    return dict(
        llm=cfg.kl_llm_model,
        embed=cfg.kl_embed_model,
        rerank=cfg.kl_rerank_model,
        top_k=cfg.kl_top_k,
        threshold=cfg.kl_similarity,
        timeout=cfg.kl_ai_timeout,
        chat_tokens=cfg.kl_chat_max_tokens,
        reason_tokens=cfg.kl_reason_max_tokens,
        knowledge_tokens=cfg.kl_ai_max_tokens,
        reason_timeout=cfg.kl_reason_timeout,
        web_search=provider.can_search(cfg),
        context=cfg.kl_context_chars,
        dimension=cfg.kl_embed_dimension,
    )


@router.post("/test")
def test_connection(user: CurrentUser, db: Db, cfg: Config):
    limit(db, user.id, "test", 6)
    result = {}
    if cfg.kl_embed_model:
        result["dimension"] = len(provider.embed(cfg, ["知识库连接测试"])[0])
    if cfg.kl_rerank_model:
        result["rerank"] = provider.rerank(cfg, "测试", ["测试连接"]) == [0]
    if cfg.kl_llm_model:
        if not "".join(
            provider.complete(cfg, [{"role": "user", "content": "请只回复 OK"}], thinking=False)
        ).strip():
            raise provider.unavailable()
        result["llm"] = True
    if not result:
        raise conflict("系统尚未配置模型，当前可使用关键词检索和原文摘录")
    return result


def state(source, cfg):
    if not source or source.status == "off":
        return "off"
    if source.profile != provider.profile(cfg):
        return "stale"
    return source.status


@router.get("/sources")
def sources(
    db: Db,
    user: CurrentUser,
    cfg: Config,
    filters: Scope = Depends(),
    page: int = Query(1, ge=1, le=100000),
    q: str = Query("", max_length=100),
):
    conditions = search.scope_conditions(user.id, filters)
    if q:
        if "\0" in q:
            raise Problem(422, "invalid_query", "无效搜索词")
        conditions.append(Document.title.icontains(q, autoescape=True))
    query = (
        select(Document.id, Document.title, Source)
        .outerjoin(Source, search.JOIN_SOURCE)
        .where(*conditions)
    )
    stats = {"total": 0, "ready": 0, "pending": 0, "failed": 0, "stale": 0, "chunks": 0}
    counts = db.execute(
        select(Source.status, Source.profile, func.count(Document.id), func.sum(Source.count))
        .select_from(Document)
        .outerjoin(Source, search.JOIN_SOURCE)
        .where(*conditions)
        .group_by(Source.status, Source.profile)
    )
    for status, key, count, chunks in counts:
        stats["total"] += count
        if status in (None, "off"):
            continue
        if key != provider.profile(cfg):
            stats["stale"] += count
        elif status == "ready":
            stats["ready"] += count
            stats["chunks"] += chunks
        elif status == "failed":
            stats["failed"] += count
        else:
            stats["pending"] += count
    items = []
    for doc, title, s in db.execute(
        query.order_by(Document.updated_at.desc(), Document.id).limit(30).offset((page - 1) * 30)
    ):
        status = state(s, cfg)
        items.append(
            dict(
                id=doc,
                title=title,
                status=status,
                url=s and s.url,
                fetched_at=s and s.fetched_at,
                count=s.count if status == "ready" else 0,
                progress=s and s.progress,
                error=s and s.error,
                indexed_at=s and s.indexed_at,
                dimension=s and s.dimension,
            )
        )
    return {"items": items, **stats}


@router.post("/sources")
def index(payload: IndexAction, db: Db, user: CurrentUser, cfg: Config):
    owner = user.id
    limit(db, owner, "index", 100)
    lock(db, owner)
    if not (payload.document or payload.folder or payload.tag or payload.all_documents):
        raise conflict("请选择文档、目录、标签或明确选择全部文档")
    query = (
        select(Document.id, Source)
        .outerjoin(Source, search.JOIN_SOURCE)
        .where(*search.scope_conditions(owner, payload))
    )
    if payload.action == "add":
        query = query.where(
            (Source.status.is_(None))
            | Source.status.in_(["off", "failed", "stale"])
            | (Source.profile != provider.profile(cfg))
        )
    else:
        query = query.where(Source.status != "off")
    rows = db.execute(query.order_by(Document.id).limit(501)).all()
    if not rows and payload.document and payload.action != "add":
        raise missing()
    if payload.document and not rows:
        knowledge.document(db, owner, payload.document, visible=True)
    if len(rows) > 500 and payload.action != "add":
        raise conflict("一次最多重建或移出 500 篇，请缩小范围")
    count = 0
    for doc, source in rows[:500]:
        if source is None:
            source = Source(document_id=doc, owner_id=owner)
            db.add(source)
        if payload.action == "remove":
            indexing.clear(db, source, "off")
        else:
            if payload.action == "rebuild":
                source.indexed_at = None
            source.profile = provider.profile(cfg)
            indexing.queue(source)
        count += 1
    db.commit()
    return {"changed": count, "more": len(rows) > 500}


def fetch_page(url, cfg):
    try:
        url = web.canonical(url)
    except (ValueError, UnicodeError):
        raise Problem(422, "invalid_url", "请输入不含账号的公开 HTTP 或 HTTPS 网页地址") from None
    result = extract.isolated("web.py", url.encode(), cfg.kl_web_timeout)
    if result.get("error"):
        raise extract.invalid(result["error"])
    title, body = extract.html_text(bytes.fromhex(result["html"]))
    if len(body) > 600000:
        raise extract.invalid("网页正文超过 60 万字符")
    title = " ".join((title or result["url"]).replace("\0", "").split())[:180]
    return result["url"], title, body


@router.post("/web", status_code=201)
def import_page(payload: WebImport, db: Db, user: CurrentUser, cfg: Config, request: Request):
    owner = user.id
    limit(db, owner, "web", 12)
    url, title, body = fetch_page(payload.url, cfg)
    require_user(request, db, cfg)
    if db.scalar(select(Source.document_id).where(Source.owner_id == owner, Source.url == url)):
        raise conflict("已收录此网页，请刷新原文档或检查回收站")
    item = documents.create(
        db, owner, DocumentCreate(title=title, body=body, folder_id=payload.folder)
    )
    source = Source(
        owner_id=owner,
        document_id=item.id,
        url=url,
        fetched_at=now(),
        fetched_hash=digest(body),
        profile=provider.profile(cfg),
    )
    indexing.queue(source)
    db.add(source)
    db.commit()
    return {"id": item.id, "title": item.title}


@router.post("/web/{doc}")
def refresh_page(doc: UUID, db: Db, user: CurrentUser, cfg: Config, request: Request):
    owner = user.id
    source = db.get(Source, (doc, owner))
    if not source or not source.url:
        raise missing()
    old_url = source.url
    limit(db, owner, "web", 12)
    url, title, body = fetch_page(old_url, cfg)
    require_user(request, db, cfg)
    item = knowledge.document(db, owner, doc, visible=True)
    source = db.get(Source, (doc, owner), populate_existing=True, with_for_update=True)
    if not source or source.url != url or source.fetched_hash != digest(item.body):
        raise conflict("网页地址已改变或正文已在本地编辑，已保留原文")
    if item.body != body:
        item.body = body
        item.revision += 1
        item.updated_at = now()
        documents.save_snapshot(db, item)
    source.fetched_hash = digest(body)
    source.fetched_at = now()
    db.commit()
    return {"id": doc, "revision": item.revision, "web_title": title}


def owned_chat(db, owner, chat_id):
    item = db.scalar(select(Chat).where(Chat.owner_id == owner, Chat.id == chat_id))
    if not item:
        raise missing()
    return item


@router.get("/chats")
def list_chats(db: Db, user: CurrentUser):
    return [
        dict(row._mapping)
        for row in db.execute(
            select(Chat.id, Chat.title, Chat.updated_at)
            .where(Chat.owner_id == user.id)
            .order_by(Chat.updated_at.desc())
        )
    ]


@router.post("/chats", status_code=201)
def create(payload: CreateChat, db: Db, user: CurrentUser):
    owner = user.id
    limit(db, owner, "create", 60)
    lock(db, owner)
    item = Chat(owner_id=owner, title=payload.title)
    db.add(item)
    db.commit()
    return {"id": item.id, "title": item.title}


@router.patch("/chats/{chat_id}")
def rename(chat_id: UUID, payload: CreateChat, db: Db, user: CurrentUser):
    item = owned_chat(db, user.id, chat_id)
    item.title = payload.title
    db.commit()
    return {"id": item.id, "title": item.title}


@router.delete("/chats/{chat_id}", status_code=204)
def remove(chat_id: UUID, db: Db, user: CurrentUser):
    db.delete(owned_chat(db, user.id, chat_id))
    db.commit()
    return Response(status_code=204)


@router.get("/chats/{chat_id}")
def history(chat_id: UUID, db: Db, user: CurrentUser):
    owned_chat(db, user.id, chat_id)
    return [
        dict(row._mapping)
        for row in db.execute(
            select(
                Turn.id,
                Turn.question,
                Turn.answer,
                Turn.scope,
                Turn.mode,
                Turn.evidence,
                Turn.timings,
                Turn.created_at,
            )
            .where(Turn.owner_id == user.id, Turn.chat_id == chat_id)
            .order_by(Turn.created_at)
        )
    ]


def release(owner, chat_id, request_id):
    with Session(get_engine()) as db:
        db.execute(
            update(Chat)
            .where(Chat.id == chat_id, Chat.owner_id == owner, Chat.request_id == request_id)
            .values(request_id=None, busy_until=None, updated_at=Chat.updated_at)
        )
        db.commit()


def recent_context(db, owner, chat_id, payload, scope, cfg):
    rounds = 6 if payload.direct else 3
    query = (
        select(Turn)
        .where(Turn.owner_id == owner, Turn.chat_id == chat_id)
        .order_by(Turn.created_at.desc())
        .limit(rounds + 1)
    )
    if payload.direct:
        query = query.options(defer(Turn.evidence, raiseload=True))
    last = db.scalars(query).all()
    if payload.regenerate:
        if not last or last[0].id != payload.regenerate or last[0].question != payload.question:
            raise conflict("仅可重新生成最近一次回答")
        previous = last[0].mode
        if last[0].scope.get("web_query"):
            raise conflict("联网问题请确认搜索词后重新发送")
        if (payload.direct or previous in DIRECT_MODES) and previous != payload.mode:
            raise conflict("请在原模式下重新生成，切换模式后请发送新问题")
        last = last[1:]
    # Neither past private conversations nor previous web content should cross this boundary.
    if payload.web_query:
        return []
    context = []
    remaining = cfg.kl_context_chars
    requested_scope = scope.model_dump(mode="json")
    for turn in last[:rounds]:
        # An unrestricted document scope still belongs to the knowledge base.
        if (turn.mode in DIRECT_MODES) != payload.direct or turn.scope != requested_scope:
            break
        if payload.direct:
            remaining -= len(turn.question)
            if remaining <= 0:
                break
            reply = turn.answer[:remaining]
            context.insert(0, {"question": turn.question, "answer": reply})
            remaining -= len(reply)
            continue
        if turn.evidence:
            ids = [UUID(row["chunk"]) for row in turn.evidence]
            if len(
                db.scalars(search.base_query(owner, scope, cfg).where(Chunk.id.in_(ids))).all()
            ) != len(ids):
                break
        context.insert(0, {"question": turn.question[:300], "answer": turn.answer[:400]})
    return context


def continuation(db, owner, chat_id, payload, cfg):
    turn = db.scalar(
        select(Turn)
        .where(Turn.owner_id == owner, Turn.chat_id == chat_id)
        .order_by(Turn.created_at.desc())
        .limit(1)
    )
    if (
        not turn
        or turn.id != payload.continue_from
        or turn.question != payload.question
        or turn.timings.get("incomplete") not in answer.INTERRUPTIONS.values()
        or (turn.mode if turn.mode in DIRECT_MODES else "knowledge")
        != (payload.mode if payload.direct else "knowledge")
    ):
        raise conflict("只能在原模式下继续最近一条未完成的回答")
    if len(turn.answer) >= answer.MAX_ANSWER:
        raise conflict("本条回答已达长度上限，请另起问题")
    scope = Scope.model_validate({key: turn.scope.get(key) for key in Scope.model_fields})
    answer.check_sources(db, owner, scope, cfg, turn.evidence)
    return scope, dict(
        text=turn.answer, evidence=turn.evidence, web_query=turn.scope.get("web_query")
    )


@router.post("/chats/{chat_id}/ask")
def ask(chat_id: UUID, payload: Ask, db: Db, user: CurrentUser, cfg: Config):
    owner = user.id
    limit(db, owner, "ask", 50)
    if payload.web_query:
        if not provider.can_search(cfg):
            raise conflict("联网搜索不可用，请检查 DeepSeek 官方服务配置或关闭联网搜索")
        limit(db, owner, "search", 20)
    lock(db, owner)
    chat = owned_chat(db, owner, chat_id)
    if chat.busy_until and chat.busy_until > now():
        raise conflict("该会话已有回答正在生成")
    if (payload.direct or payload.continue_from) and not cfg.kl_llm_model:
        raise conflict("未配置生成模型，请先配置模型服务或切换至知识库查找原文")
    prior = None
    if payload.continue_from:
        scope, prior = continuation(db, owner, chat_id, payload, cfg)
        context = []
    else:
        scope = Scope.model_validate(payload.model_dump(include=set(Scope.model_fields)))
        context = recent_context(db, owner, chat_id, payload, scope, cfg)
    request_id = chat.request_id = uuid4()
    chat.busy_until = now() + timedelta(seconds=cfg.kl_ai_timeout * 3 + cfg.kl_reason_timeout + 60)
    db.commit()

    async def events():
        cancelled = threading.Event()
        stream = answer.run(
            cfg, owner, chat_id, request_id, payload, scope, context, cancelled, prior
        )
        try:
            while event := await asyncio.to_thread(next, stream, None):
                yield json.dumps(event, ensure_ascii=False) + "\n"
                if event["type"] == "done":
                    return
        except Exception as exc:
            if not isinstance(exc, Problem):
                log.error("answer failed kind=%s", type(exc).__name__)
            message = exc.message if isinstance(exc, Problem) else "回答生成失败，请重试"
            yield json.dumps({"type": "error", "message": message}) + "\n"
        finally:
            cancelled.set()
            await asyncio.shield(asyncio.to_thread(release, owner, chat_id, request_id))

    return StreamingResponse(
        events(), media_type="application/x-ndjson", headers={"X-Accel-Buffering": "no"}
    )
