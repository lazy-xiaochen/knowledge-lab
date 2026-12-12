from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.db import get_engine
from app.models.knowledge import Document
from app.repositories import knowledge


def create(client, title: str, **data) -> dict:
    response = client.post("/api/documents", json={"title": title, **data})
    assert response.status_code == 201, response.text
    return response.json()


def test_folder_tree_move_and_tag_crud(registered):
    client, _, _ = registered()
    parent = client.post("/api/folders", json={"name": "课程"}).json()
    child = client.post("/api/folders", json={"name": "实验", "parent_id": parent["id"]}).json()
    assert client.post("/api/folders", json={"name": "课程"}).status_code == 409
    assert (
        client.put(
            "/api/folders/" + parent["id"], json={"name": "课程", "parent_id": child["id"]}
        ).status_code
        == 409
    )
    assert client.delete("/api/folders/" + parent["id"]).status_code == 409
    tag = client.post("/api/tags", json={"name": "数据库"}).json()
    item = create(client, "实验记录", folder_id=child["id"], tag_ids=[tag["id"]])
    assert client.put("/api/tags/" + tag["id"], json={"name": "PostgreSQL"}).status_code == 200
    assert (
        client.put(
            "/api/folders/" + child["id"], json={"name": "数据库实验", "parent_id": parent["id"]}
        ).status_code
        == 200
    )
    assert client.delete("/api/folders/" + child["id"]).status_code == 204
    assert client.delete("/api/tags/" + tag["id"]).status_code == 204
    updated = client.get("/api/documents/" + item["id"]).json()
    assert updated["folder_id"] == parent["id"]
    assert updated["tag_ids"] == []
    assert updated["revision"] == 3


def test_isolation_and_write_rollback(registered):
    alice, _, _ = registered()
    bob, _, _ = registered()
    tag = alice.post("/api/tags", json={"name": "私密标签"}).json()
    folder = alice.post("/api/folders", json={"name": "私密目录"}).json()
    document = create(alice, "仅自己可见", body="private content", tag_ids=[tag["id"]])
    path = "/api/documents/" + document["id"]
    assert bob.get(path).status_code == 404
    assert bob.get(path + "/versions").status_code == 404
    assert bob.get(path + "/markdown").status_code == 404
    assert bob.get(path + "/links").status_code == 404
    assert bob.patch(path, json={"title": "try", "expected_revision": 1}).status_code == 404
    assert bob.delete("/api/folders/" + folder["id"]).status_code == 404
    assert bob.put("/api/tags/" + tag["id"], json={"name": "try"}).status_code == 404
    result = bob.post("/api/documents", json={"title": "rollback", "tag_ids": [tag["id"]]})
    assert result.status_code == 404
    assert bob.get("/api/documents").json()["total"] == 0
    result = alice.patch(
        path,
        json={
            "body": "overwritten?",
            "expected_revision": 1,
            "tag_ids": [str(uuid4())],
        },
    )
    assert result.status_code == 404
    assert alice.get(path).json()["body"] == "private content"
    assert alice.get(path).json()["tag_ids"] == [tag["id"]]
    assert len(alice.get(path + "/versions").json()) == 1
    with Session(get_engine()) as db:
        assert (
            db.scalar(
                select(func.count()).select_from(Document).where(Document.title == "rollback")
            )
            == 0
        )


def test_revision_conflict_and_version_restore(registered, new_client):
    client, _, _ = registered()
    second = new_client()
    second.cookies.update(client.cookies)
    item = create(client, "Original", body="Version one.")
    path = "/api/documents/" + item["id"]
    old = client.patch(path, json={"body": "Version two.", "expected_revision": 1})
    assert old.status_code == 200
    conflict = second.patch(path, json={"body": "Stale edit", "expected_revision": 1})
    assert (conflict.status_code, conflict.json()["error"]["code"]) == (409, "revision_conflict")
    restored = second.post(path + "/versions/1/restore", json={"expected_revision": 2})
    assert restored.status_code == 200
    assert (restored.json()["revision"], restored.json()["body"]) == (3, "Version one.")
    assert client.get(path + "/versions/2").json()["body"] == "Version two."


def test_failed_save_detail_rolls_back_body_history_links_and_tags(registered, monkeypatch):
    client, _, _ = registered()
    target = create(client, "引用目标")
    tag = client.post("/api/tags", json={"name": "原标签"}).json()
    original = create(client, "原文", body="原始正文", tag_ids=[tag["id"]])
    path = "/api/documents/" + original["id"]

    def fail_tag_read(db, owner, ids):
        # Fail the response lookup after all writes have reached PostgreSQL.
        db.flush()
        db.execute(text("SELECT 1 / 0"))

    with monkeypatch.context() as patch:
        patch.setattr(knowledge, "document_tags", fail_tag_read)
        failed = client.patch(
            path,
            json={
                "expected_revision": 1,
                "body": f"[新链接](/documents/{target['id']})",
                "tag_ids": [],
            },
        )
    assert failed.status_code == 500
    assert failed.json()["error"]["code"] == "server_error"
    assert client.get(path).json() == original
    assert [v["revision"] for v in client.get(path + "/versions").json()] == [1]
    assert client.get(path + "/links").json()["outbound"] == []
    retry = client.patch(path, json={"expected_revision": 1, "body": "重新保存"})
    assert retry.status_code == 200
    assert client.get(path + "/versions/2").json()["body"] == "重新保存"


def test_two_concurrent_edits_never_both_commit(registered, new_client):
    client, _, _ = registered()
    alternate = new_client()
    alternate.cookies.update(client.cookies)
    item = create(client, "Concurrency")
    path = "/api/documents/" + item["id"]

    def edit(which, body):
        return which.patch(path, json={"body": body, "expected_revision": 1})

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(edit, client, "First")
        second = executor.submit(edit, alternate, "Second")
        assertions = [first.result(), second.result()]
    assert sorted(response.status_code for response in assertions) == [200, 409]
    winner = next(response.json()["body"] for response in assertions if response.status_code == 200)
    assert client.get(path).json()["body"] == winner
    assert [v["revision"] for v in client.get(path + "/versions").json()] == [2, 1]
    assert client.get(path + "/versions/2").json()["body"] == winner


def test_chinese_english_literal_search_ranking_tags_and_pages(registered):
    client, _, _ = registered()
    tag = client.post("/api/tags", json={"name": "索引"}).json()
    exact = create(
        client, "知识", body="Redis 无关。PostgreSQL 测试 100%_可靠", tag_ids=[tag["id"]]
    )
    create(client, "数据设计", body="知识系统 POSTGRESQL")
    create(client, "数字", body="100xA可靠")
    results = client.get("/api/documents", params={"q": "知识 postgresql", "page_size": 1}).json()
    assert (results["total"], results["items"][0]["id"]) == (2, exact["id"])
    assert "PostgreSQL" in results["items"][0]["snippet"]
    assert (
        len(
            client.get("/api/documents", params={"q": "知识", "page_size": 1, "page": 2}).json()[
                "items"
            ]
        )
        == 1
    )
    assert client.get("/api/documents", params={"q": "知", "tag": tag["id"]}).json()["total"] == 1
    assert client.get("/api/documents", params={"q": "100%_可靠"}).json()["total"] == 1
    assert client.get("/api/documents", params={"q": "%' OR 1=1--"}).json()["total"] == 0


def test_links_trash_restore_purge_and_real_statistics(registered):
    client, _, _ = registered()
    target = create(client, "实验主题")
    source = create(client, "实验笔记", body=f"Related [实验主题](/documents/{target['id']})")
    target_path = "/api/documents/" + target["id"]
    source_path = "/api/documents/" + source["id"]
    assert client.get(target_path + "/links").json()["inbound"] == [
        {"id": source["id"], "title": "实验笔记"}
    ]
    assert client.get("/api/graph").json()["edges"] == [
        {"source": source["id"], "target": target["id"]}
    ]
    assert client.post(source_path + "/visit").status_code == 204
    favorite = client.patch(
        source_path, json={"expected_revision": 1, "favorite": True, "pinned": True}
    )
    assert favorite.status_code == 200
    assert client.get("/api/documents", params={"scope": "favorite"}).json()["total"] == 1
    assert client.get("/api/documents", params={"scope": "recent"}).json()["total"] == 1

    assert client.delete(target_path + "?expected_revision=1").status_code == 204
    assert client.get("/api/graph").json()["edges"] == []
    assert client.get("/api/documents", params={"scope": "trash"}).json()["total"] == 1
    assert client.post(target_path + "/restore", json={"expected_revision": 2}).status_code == 200
    assert len(client.get("/api/graph").json()["edges"]) == 1
    assert client.delete(target_path + "/permanent?expected_revision=3").status_code == 409
    assert client.delete(target_path + "?expected_revision=3").status_code == 204
    assert client.delete(target_path + "/permanent?expected_revision=4").status_code == 204
    assert client.get(target_path).status_code == 404
    assert client.get("/api/graph").json()["edges"] == []
    stats = client.get("/api/stats?timezone=Asia%2FShanghai").json()
    assert stats["documents"] == 1
    assert stats["recent_views"][0]["id"] == source["id"]
    assert sum(point["edits"] for point in stats["activity"]) == 1


def test_validation_does_not_echo_private_inputs(registered):
    client, _, _ = registered()
    response = client.patch(
        "/api/documents/not-a-uuid", json={"secret": "private-validation-input"}
    )
    assert response.status_code == 422
    assert "private-validation-input" not in response.text
    assert client.get("/api/does-not-exist").json()["error"]["code"] == "not_found"
    assert client.get("/api/health").json()["database"] == "ready"
