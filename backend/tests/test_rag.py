import json
import secrets
from datetime import timedelta
from io import BytesIO
from threading import Event
from uuid import UUID, uuid4
from zipfile import ZipFile

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.rag import continuation, recent_context
from app.core.config import get_settings
from app.core.db import get_engine
from app.core.errors import Problem
from app.models.base import now
from app.models.rag import Chat, Chunk, Source, Vector
from app.rag import answer, extract, indexing, online, provider, search, web
from app.schemas.rag import Ask, Scope
from tests.test_documents import create


def drain():
    for _ in range(100):
        if not indexing.run_one(get_settings()):
            return
    pytest.fail("index queue did not settle")


def ask(client, chat, question, **options):
    response = client.post(f"/api/ai/chats/{chat}/ask", json={"question": question, **options})
    assert response.status_code == 200, response.text
    events = [json.loads(row) for row in response.text.splitlines()]
    assert events[0]["type"] == "sources" and events[-1]["type"] == "done", events
    return {
        **events[-1],
        "evidence": events[0]["evidence"],
        "answer": (
            ""
            if events[-1]["mode"] in ("chat", "reason") and not options.get("web_query")
            else "\n\n"
        ).join(x["text"] for x in events if x["type"] == "delta"),
    }


def add(client, doc):
    result = client.post("/api/ai/sources", json={"action": "add", "document": doc})
    assert result.status_code == 200, result.text
    drain()


@pytest.mark.parametrize("mode", ["chat", "reason"])
def test_direct_modes_do_not_retrieve_or_leak_knowledge(registered, monkeypatch, mode):
    client, _, _ = registered()
    other, _, _ = registered()
    doc = create(client, "课程", body="私有资料编号 COURSE513")["id"]
    add(client, doc)
    chat = client.post("/api/ai/chats", json={}).json()["id"]
    path = f"/api/ai/chats/{chat}"
    first = ask(client, chat, "COURSE513")
    assert first["mode"] == "extract" and first["evidence"]
    data = {"question": "COURSE513", "mode": mode}
    assert other.post(path + "/ask", json=data).status_code == 404
    assert client.post(path + "/ask", json=data).status_code == 409
    for key in ("document", "tag", "folder"):
        assert client.post(path + "/ask", json={**data, key: doc}).status_code == 422
    cfg = get_settings()
    with Session(get_engine()) as db:
        row = db.get(Chat, UUID(chat))
        context = recent_context(db, row.owner_id, row.id, Ask(**data), Scope(), cfg)
        assert not context
    # Exercise a real provider connection failure. It must never fall back to a matching note.
    monkeypatch.setattr(cfg, "kl_llm_base", "http://127.0.0.1:1/v1")
    monkeypatch.setattr(cfg, "kl_llm_model", "unreachable")
    private_value = secrets.token_hex(24)
    monkeypatch.setattr(cfg, "kl_llm_key", SecretStr(private_value))
    assert private_value not in client.get("/api/ai/config").text
    assert client.post(path + "/ask", json={**data, "regenerate": first["id"]}).status_code == 409
    result = client.post(path + "/ask", json=data)
    events = [json.loads(row) for row in result.text.splitlines()]
    assert events[0] == {"type": "sources", "evidence": []}
    assert events[-1]["type"] == "error" and "模型" in events[-1]["message"]
    assert "私有资料" not in result.text and private_value not in result.text
    assert len(client.get(path).json()) == 1
    # A subsequent knowledge question with no matches must still refuse without a model call.
    assert ask(client, chat, "ZZ9910")["mode"] == "refused"


def test_direct_request_roles_and_thinking_options(database):
    question = "你好，请比较两种方案"
    plain = answer.direct_messages(Ask(mode="chat", question=question), [])
    reason = answer.direct_messages(Ask(mode="reason", question=question), [])
    assert plain[-1] == reason[-1] == {"role": "user", "content": question}
    assert plain[0]["role"] == reason[0]["role"] == "system"
    assert plain[0] != reason[0]
    cfg = get_settings().model_copy(
        update={"kl_llm_base": "https://api.deepseek.com/v1/", "kl_llm_model": "deepseek-flash"}
    )
    assert provider.completion_payload(cfg, plain, False)["thinking"] == {"type": "disabled"}
    assert provider.completion_payload(cfg, plain, False)["max_tokens"] == 4096
    analysis = provider.completion_payload(cfg, reason, True)
    assert analysis["thinking"] == {"type": "enabled"} and "temperature" not in analysis
    assert analysis["max_tokens"] == 8192
    cfg.kl_ai_max_tokens = 1800
    assert provider.completion_payload(cfg, plain, False, knowledge=True)["max_tokens"] == 1800
    assert provider.completion_payload(cfg, reason, True)["max_tokens"] == 8192
    assert "thinking" not in provider.completion_payload(cfg, plain, None)
    cfg.kl_llm_base = "https://api.deepseek.com.example.org/v1"
    assert "thinking" not in provider.completion_payload(cfg, reason, True)


def test_web_search_requires_consent_and_first_party_endpoint(registered, monkeypatch):
    client, _, _ = registered()
    chat = client.post("/api/ai/chats", json={}).json()["id"]
    path = f"/api/ai/chats/{chat}/ask"
    cfg = get_settings()
    assert client.get("/api/ai/config").json()["web_search"] is False
    assert Ask(question="你可以联网吗").web_query is None
    for invalid in (" ", "a" * 129, "line\nfeed"):
        assert client.post(path, json={"question": "q", "web_query": invalid}).status_code == 422
    for flag in ("regenerate", "continue_from"):
        assert (
            client.post(
                path, json={"question": "q", "web_query": "Python", flag: str(uuid4())}
            ).status_code
            == 422
        )
    private = secrets.token_hex(24)
    monkeypatch.setattr(cfg, "kl_llm_key", SecretStr(private))
    monkeypatch.setattr(cfg, "kl_llm_model", "deepseek-flash")
    for base in (
        "https://api.deepseek.com.example.org",
        "https://elsewhere.org/v1",
        "http://api.deepseek.com",
    ):
        monkeypatch.setattr(cfg, "kl_llm_base", base)
        assert not provider.can_search(cfg)
        assert client.post(path, json={"question": "q", "web_query": "Python"}).status_code == 409
    monkeypatch.setattr(cfg, "kl_llm_base", "https://api.deepseek.com/v1")
    config = client.get("/api/ai/config")
    assert config.json()["web_search"] and private not in config.text
    monkeypatch.setattr(cfg, "kl_web_search_enabled", False)
    assert client.post(path, json={"question": "q", "web_query": "Python"}).status_code == 409
    assert client.get(f"/api/ai/chats/{chat}").json() == []


def test_search_transport_only_sends_explicit_query(database, monkeypatch):
    # Inspect the prepared HTTP request and stop before any external network I/O.
    cfg = get_settings().model_copy(
        update={
            "kl_llm_model": "deepseek-flash",
            "kl_llm_base": "https://api.deepseek.com",
            "kl_llm_key": SecretStr(secrets.token_hex(24)),
        }
    )
    checked = []

    def inspect_request(client, request, **kwargs):
        assert request.method == "POST"
        assert str(request.url) == "https://api.deepseek.com/v1/tools/search"
        assert not client.follow_redirects and not client.trust_env
        assert json.loads(request.content) == {"query": "SVM", "count": 5, "need_content": False}
        checked.append(True)
        raise httpx.ConnectError("blocked before network")

    monkeypatch.setattr(httpx.Client, "send", inspect_request)
    with pytest.raises(Problem, match="model_interrupted"):
        online.search(cfg, "SVM")
    assert checked == [True]


def test_web_evidence_and_context_budget(database):
    # Exercise the result parser independently using public documentation metadata.
    row = dict(url="https://docs.python.org/3/#contents", title="Python", snippet="Python 文档目录")
    results = online.sources(
        {
            "results": [
                row,
                row,
                {**row, "url": "file:///etc/hosts"},
                {**row, "url": "https://127.0.0.1/"},
                {**row, "url": "https://user:pwd@example.org"},
            ]
        }
    )
    assert len(results) == 1 and results[0]["kind"] == "web"
    assert results[0]["url"] == "https://docs.python.org/3/"
    assert online.sources({"results": []}) == []
    for invalid in (
        {},
        {"results": {}},
        {"results": [{"url": "javascript:void(0)", "summary": "无效来源"}]},
    ):
        with pytest.raises(Problem):
            online.sources(invalid)
    cfg = get_settings().model_copy(update={"kl_context_chars": 1000, "kl_top_k": 2})
    notes = [dict(title="笔记", section="第一章", text="课程" * 600)]
    mixed = online.combine(cfg, notes, results)
    assert [item["title"] for item in mixed] == ["Python", "笔记"]
    assert sum(len(item["text"]) for item in mixed) <= 1000
    assert answer.verified('{"text":"文档目录","refs":[[1,"文档目录"]]}', mixed) == "文档目录 [1]"
    with pytest.raises(Problem):
        answer.verified('{"text":"文档目录","refs":[[2,"文档目录"]]}', mixed)


@pytest.mark.parametrize("code,reason", list(answer.INTERRUPTIONS.items()))
def test_keep_interrupted_text_and_append_without_extra_newlines(code, reason):
    # Interrupt a text iterator, without substituting any model or API response.
    text = "请解释支持向量机"
    output = answer.collect(iter(text), "", False, Event())
    assert [next(output)["text"] for _ in range(4)] == list(text[:4])
    with pytest.raises(StopIteration) as partial:
        output.throw(Problem(502, code, "中断"))
    assert partial.value.value == (text[:4], reason)
    resumed = answer.collect(iter([text[4:]]), text[:4], False, Event())
    assert next(resumed)["text"] == text[4:]
    with pytest.raises(StopIteration) as done:
        next(resumed)
    assert done.value.value == (text, None)
    output = answer.collect(iter([text]), "", False, Event())
    next(output)
    with pytest.raises(Problem):
        output.throw(provider.unavailable())


def test_partial_persistence_and_continuation_ownership(registered):
    client, _, _ = registered()
    other, _, _ = registered()
    doc = create(client, "课程笔记", body="支持向量机 SVM 课程笔记")["id"]
    add(client, doc)
    chat = UUID(client.post("/api/ai/chats", json={}).json()["id"])
    path = f"/api/ai/chats/{chat}"
    cfg = get_settings()
    request_id = uuid4()
    with Session(get_engine()) as db:
        row = db.get(Chat, chat)
        owner = row.owner_id
        row.request_id = request_id
        db.commit()
    scope = Scope(document=doc)
    request = Ask(question="SVM", document=doc)
    stream = answer.run(cfg, owner, chat, request_id, request, scope, [], Event())
    assert next(stream)["type"] == "sources"
    text = next(stream)["text"]
    assert "支持向量机" in text
    done = stream.throw(Problem(504, "model_timeout", "超时"))
    assert done["type"] == "done" and done["timings"]["incomplete"] == "timeout"
    turn = client.get(path).json()[0]
    assert turn["answer"] == text
    resume = Ask(question="SVM", continue_from=turn["id"])
    assert other.post(path + "/ask", json=resume.model_dump(mode="json")).status_code == 404
    with Session(get_engine()) as db:
        original, prior = continuation(db, owner, chat, resume, cfg)
        assert original == scope and prior["text"] == text
        with pytest.raises(Problem):
            continuation(db, owner, chat, resume.model_copy(update={"mode": "chat"}), cfg)
    assert (
        client.post("/api/ai/sources", json={"action": "remove", "document": doc}).status_code
        == 200
    )
    with Session(get_engine()) as db, pytest.raises(Problem):
        continuation(db, owner, chat, resume, cfg)


def test_index_lifecycle_and_owner_scopes(registered):
    client, _, _ = registered()
    other, _, _ = registered()
    folder = client.post("/api/folders", json={"name": "理学院"}).json()["id"]
    tag = client.post("/api/tags", json={"name": "新生"}).json()["id"]
    doc = create(
        client,
        "选课公告",
        body="## 秋季学期\n\n选课代码 CS197，选课地点在春晖楼。",
        folder_id=folder,
        tag_ids=[tag],
    )["id"]
    create(client, "不在范围内", body="仅供参考")
    batch = client.post("/api/ai/sources", json={"action": "add", "folder": folder, "tag": tag})
    assert batch.json()["changed"] == 1
    drain()
    assert client.get("/api/ai/sources").json()["ready"] == 1
    assert other.get("/api/ai/sources", params={"document": doc}).json()["total"] == 0
    assert other.post("/api/ai/sources", json={"action": "add", "document": doc}).status_code == 404
    chat = client.post("/api/ai/chats", json={}).json()["id"]
    path = "/api/ai/chats/" + chat
    for method in ["GET", "PATCH", "DELETE"]:
        assert other.request(method, path, json={"title": "未知"}).status_code == 404
    assert other.post(path + "/ask", json={"question": "课程"}).status_code == 404
    first = ask(client, chat, "CS197", tag=tag, folder=folder)
    assert first["mode"] == "extract"
    assert "春晖楼" in first["answer"]
    assert first["evidence"][0]["section"] == "秋季学期"
    follow = ask(client, chat, "那地点呢？", tag=tag, folder=folder)
    assert "春晖楼" in follow["answer"]
    regenerated = ask(client, chat, "那地点呢？", tag=tag, folder=folder, regenerate=follow["id"])
    assert regenerated["id"] == follow["id"]
    assert len(client.get(path).json()) == 2
    assert ask(client, chat, "CS197", tag=str(uuid4()))["mode"] == "refused"
    response = client.patch(
        "/api/documents/" + doc,
        json={"expected_revision": 1, "body": "选课代码 CS201，地点变更至学术楼。"},
    )
    assert response.status_code == 200
    assert client.get("/api/ai/sources").json()["pending"] == 1
    assert ask(client, chat, "CS197", document=doc)["evidence"] == []
    with Session(get_engine()) as db:
        source = db.scalar(select(Source).where(Source.document_id == UUID(doc)))
        source.status = "running"
        source.lease = uuid4()
        source.due = now() - timedelta(seconds=1)
        db.commit()
    drain()
    next_turn = ask(client, chat, "CS201", document=doc)
    assert next_turn["evidence"][0]["revision"] == 2
    assert "学术楼" in next_turn["answer"]
    assert client.delete(f"/api/documents/{doc}?expected_revision=2").status_code == 204
    with Session(get_engine()) as db:
        assert not db.scalar(select(Chunk.id).where(Chunk.document_id == UUID(doc)))
    assert (
        client.post(f"/api/documents/{doc}/restore", json={"expected_revision": 3}).status_code
        == 200
    )
    assert client.get("/api/ai/sources").json()["pending"] == 1
    assert (
        client.post("/api/ai/sources", json={"action": "remove", "document": doc}).status_code
        == 200
    )
    assert client.get("/api/ai/sources").json()["pending"] == 0
    assert client.delete(path).status_code == 204
    assert client.get(path).status_code == 404


def make_docx():
    buffer = BytesIO()
    with ZipFile(buffer, "w") as file:
        file.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
        )
        file.writestr(
            "_rels/.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
        )
        file.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr><w:r><w:t>研究计划</w:t></w:r></w:p><w:p><w:r><w:t>提交编号 LAB471</w:t></w:r></w:p></w:body></w:document>',
        )
    return buffer.getvalue()


def make_pdf(text):
    stream = "BT /F1 12 Tf 10 150 Td (" + text + ") Tj ET\n"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        f"<< /Length {len(stream)} >>\nstream\n{stream}endstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    data = "%PDF-1.4\n"
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data += f"{i} 0 obj\n{obj}\nendobj\n"
    start = len(data)
    data += "xref\n0 6\n0000000000 65535 f \n" + "".join(f"{n:010} 00000 n \n" for n in offsets)
    return (data + f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n").encode()


def test_attachment_search_and_failure_handling(registered):
    client, _, _ = registered()
    doc = create(client, "课件")["id"]
    path = f"/api/documents/{doc}/attachments"
    for name, data in [
        ("研究.docx", make_docx()),
        ("参考.pdf", make_pdf("Spring term PHY601")),
        ("通知.html", "<nav>广告</nav><main><h2>报名</h2><p>培训班 WEB771</p></main>".encode()),
        ("材料.txt", b"File number TXT621"),
        ("材料.md", b"## Appendix\n\nCode MD891"),
    ]:
        res = client.post(path, files={"file": (name, data)})
        assert res.status_code == 201, res.text
    assert client.post(path, files={"file": ("bad.docx", b"bad")}).status_code == 422
    add(client, doc)
    chat = client.post("/api/ai/chats", json={}).json()["id"]
    for code, name in [
        ("LAB471", "研究.docx"),
        ("PHY601", "参考.pdf"),
        ("WEB771", "通知.html"),
        ("TXT621", "材料.txt"),
        ("MD891", "材料.md"),
    ]:
        found = ask(client, chat, code)["evidence"]
        assert found, name
        item = found[0]
        assert item["filename"] == name and code in item["text"] and "广告" not in item["text"]
        if name.endswith(".pdf"):
            assert item["page"] == 1
    assert client.delete("/api/attachments/" + item["attachment"]).status_code == 204
    assert client.get("/api/ai/sources").json()["pending"] == 1
    with pytest.raises(Problem, match="parse_error") as exc:
        extract.pages("scan.pdf", make_pdf(""))
    assert "OCR" in exc.value.message


def test_errors_privacy_and_incompatible_models(registered, monkeypatch):
    client, _, _ = registered()
    doc = create(client, "空文档")["id"]
    add(client, doc)
    item = client.get("/api/ai/sources").json()["items"][0]
    assert item["status"] == "failed" and "空" in item["error"]
    second = create(client, "复习", body="期末复习指南")["id"]
    add(client, second)
    cfg = get_settings()
    monkeypatch.setattr(cfg, "kl_embed_model", "changed")
    monkeypatch.setattr(cfg, "kl_embed_base", "http://127.0.0.1:1/v1")
    assert client.post("/api/ai/test").status_code == 502
    assert client.get("/api/ai/sources").json()["stale"] == 2
    assert "key" not in client.get("/api/ai/config").text
    assert (
        client.post("/api/ai/sources", json={"action": "add", "all_documents": True}).status_code
        == 200
    )
    drain()
    assert client.get("/api/ai/sources").json()["pending"] == 1
    client.post("/api/ai/sources", json={"action": "remove", "all_documents": True})


def test_vector_exact_ranking_and_cleanup(registered):
    # Unit basis vectors test the database cosine operation, without a model or model substitute.
    client, _, _ = registered()
    doc = UUID(create(client, "检索", body="向量存储")["id"])
    add(client, str(doc))
    cfg = get_settings()
    with Session(get_engine()) as db:
        src = db.scalar(select(Source).where(Source.document_id == doc))
        owner = src.owner_id
        src.dimension = 2
        chunk = db.scalar(select(Chunk).where(Chunk.document_id == doc))
        db.add(Vector(owner_id=owner, fingerprint="basis", embedding=[1.0, 0.0]))
        db.flush()
        chunk.fingerprint = "basis"
        db.commit()
        base = search.base_query(owner, Scope(), cfg)
        assert search.semantic(db, base, [1.0, 0.0], cfg, 5) == [chunk.id]
        assert search.semantic(db, base, [0.0, 1.0], cfg, 5) == []
        with pytest.raises(Problem):
            search.semantic(db, base, [0.0, 1.0, 0.0], cfg, 5)
    assert client.delete(f"/api/documents/{doc}?expected_revision=1").status_code == 204
    with Session(get_engine()) as db:
        assert not db.scalar(select(Vector.fingerprint).where(Vector.owner_id == owner))


def test_citation_validation_and_model_parameters():
    source = [{"text": "研究计划在星期三提交"}]
    assert (
        answer.verified('{"text":"星期三提交","refs":[[1,"星期三提交"]]}', source)
        == "星期三提交 [1]"
    )
    assert source[0]["quotes"] == ["星期三提交"]
    for line in [
        '{"text":"假引用","refs":[[2,"星期三提交"]]}',
        '{"text":"假的","refs":[[1,"星期五提交"]]}',
        '{"text":"第 6 页","refs":[[1,"星期三提交"]]}',
        '{"text":"[9]","refs":[[1,"星期三提交"]]}',
        '{"text":"https://example.org","refs":[[1,"星期三提交"]]}',
        "{}",
    ]:
        with pytest.raises(Problem):
            answer.verified(line, source)
    cfg = get_settings()
    assert provider.profile(cfg) != provider.profile(
        cfg.model_copy(update={"kl_embed_model": "other"})
    )


def test_web_address_and_structure():
    for url in [
        "file:///tmp",
        "http://localhost/",
        "http://a:b@school.edu",
        "https://[::1]/",
        "https://example.org:8080/",
    ]:
        with pytest.raises(ValueError):
            web.canonical(url)
    for host in ("127.0.0.1", "10.0.0.1", "169.254.169.254", "192.168.0.1", "0.0.0.0", "::1"):
        with pytest.raises(ValueError):
            web.public_ip(host, 80)
    assert web.canonical("https://EXAMPLE.org:443/page#a") == "https://example.org/page"
    title, body = extract.html_text(
        "<title>通知</title><nav>广告</nav><article><h2>公告</h2>开学日期</article>".encode()
    )
    assert title == "通知" and "## 公告" in body and "广告" not in body
