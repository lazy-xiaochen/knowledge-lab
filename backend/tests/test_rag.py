import json
from datetime import timedelta
from io import BytesIO
from uuid import UUID, uuid4
from zipfile import ZipFile

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_engine
from app.core.errors import Problem
from app.models.base import now
from app.models.rag import Chunk, Source, Vector
from app.rag import answer, extract, indexing, provider, search, web
from app.schemas.rag import Scope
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
        "answer": "\n\n".join(x["text"] for x in events if x["type"] == "delta"),
    }


def add(client, doc):
    result = client.post("/api/ai/sources", json={"action": "add", "document": doc})
    assert result.status_code == 200, result.text
    drain()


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
