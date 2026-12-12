import os
import secrets
import subprocess
import sys
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import psycopg
from fastapi.testclient import TestClient
from PIL import Image
from psycopg import sql
from sqlalchemy import delete, event
from sqlalchemy.orm import Session

from app.core.db import get_engine
from app.main import create_app
from app.models.knowledge import Attachment
from tests.test_documents import create


def test_attachment_content_limits_types_and_ownership(registered):
    owner, _, _ = registered()
    outsider, _, _ = registered()
    item = create(owner, "附件示例")
    path = "/api/documents/" + item["id"] + "/attachments"
    assert outsider.get(path).status_code == 404
    assert outsider.post(path, files={"file": ("other.txt", b"other")}).status_code == 404
    response = owner.post(path, files={"file": ("见解.txt", "内容".encode(), "text/plain")})
    assert response.status_code == 201, response.text
    attachment = "/api/attachments/" + response.json()["id"]
    allowed = owner.get(attachment)
    assert allowed.content.decode() == "内容"
    assert allowed.headers["content-disposition"].startswith("attachment;")
    assert (
        owner.get(attachment + "?inline=true")
        .headers["content-disposition"]
        .startswith("attachment;")
    )
    assert outsider.get(attachment).status_code == 404
    assert outsider.get(attachment + "?inline=true").status_code == 404
    assert outsider.delete(attachment).status_code == 404
    assert owner.get(attachment).content == allowed.content
    assert len(owner.get(path).json()) == 1
    assert (
        owner.post(path, files={"file": ("test.svg", b"<svg/>", "image/svg+xml")}).status_code
        == 415
    )
    assert owner.post(path, files={"file": ("fake.png", b"text", "image/png")}).status_code == 415
    assert owner.post(path, files={"file": ("../notes.txt", b"x", "text/plain")}).status_code == 422
    assert (
        owner.post(
            path, files={"file": ("test.txt", b"x" * (10 * 1024**2 + 1), "text/plain")}
        ).status_code
        == 413
    )
    image = BytesIO()
    Image.new("RGB", (3, 3), (10, 70, 40)).save(image, format="PNG")
    uploaded = owner.post(path, files={"file": ("figure.png", image.getvalue(), "image/png")})
    assert uploaded.status_code == 201, uploaded.text
    inline = owner.get("/api/attachments/" + uploaded.json()["id"] + "?inline=true")
    assert inline.headers["content-disposition"].startswith("inline;")
    assert inline.headers["x-content-type-options"] == "nosniff"
    assert inline.content == image.getvalue()
    assert owner.delete(attachment).status_code == 204
    assert owner.get(attachment).status_code == 404


def test_download_uses_one_snapshot_even_if_attachment_is_deleted(registered):
    owner, _, _ = registered()
    item = create(owner, "并发下载")
    uploaded = owner.post(
        "/api/documents/" + item["id"] + "/attachments",
        files={"file": ("sample.txt", b"original bytes")},
    )
    assert uploaded.status_code == 201
    attachment_id = uploaded.json()["id"]
    path = "/api/attachments/" + attachment_id

    def delete_after_lookup(session, obj):
        # Commit on a second connection just after the authorized row was read.
        if isinstance(obj, Attachment) and str(obj.id) == attachment_id:
            with get_engine().begin() as other:
                other.execute(delete(Attachment).where(Attachment.id == obj.id))

    event.listen(Session, "loaded_as_persistent", delete_after_lookup)
    try:
        response = owner.get(path)
    finally:
        event.remove(Session, "loaded_as_persistent", delete_after_lookup)
    assert response.status_code == 200
    assert response.content == b"original bytes"
    assert owner.get(path).status_code == 404


def test_markdown_import_is_atomic_and_export_contains_owned_data(registered):
    owner, _, _ = registered()
    other, _, _ = registered()
    create(other, "Do not export this", body="Other account")
    valid = ("files", ("日记.md", "# 中文正文".encode(), "text/markdown"))
    invalid = ("files", ("bad.md", b"\xff\xfe\xff", "text/markdown"))
    assert owner.post("/api/import/markdown", files=[valid, invalid]).status_code == 422
    assert owner.get("/api/documents").json()["total"] == 0
    imported = owner.post("/api/import/markdown", files=[valid])
    assert imported.status_code == 201, imported.text
    item = imported.json()[0]
    path = "/api/documents/" + item["id"]
    assert owner.get(path + "/markdown").text == "# 中文正文"
    response = owner.post(
        path + "/attachments", files={"file": ("notes.txt", b"attachment content")}
    )
    assert response.status_code == 201
    exported = owner.get("/api/export/knowledge")
    assert exported.status_code == 200, exported.text
    with ZipFile(BytesIO(exported.content)) as archive:
        assert len(archive.namelist()) == 3
        assert archive.read("documents/" + item["id"] + ".md").decode() == "# 中文正文"
        assert (
            archive.read("attachments/" + response.json()["id"] + ".txt") == b"attachment content"
        )
        assert b"Do not export this" not in archive.read("manifest.json")


def test_persistence_across_application_and_connection_pool_restarts(registered):
    owner, _, _ = registered()
    item = create(owner, "Durable", body="Persistent PostgreSQL content")
    get_engine().dispose()
    with TestClient(create_app()) as restarted:
        restarted.cookies.update(owner.cookies)
        response = restarted.get("/api/documents/" + item["id"])
        assert response.status_code == 200
        assert response.json()["body"] == "Persistent PostgreSQL content"


def test_verified_backup_and_guarded_restore(database, pg_connection_options, registered, tmp_path):
    owner, _, _ = registered()
    item = create(owner, "恢复演练", body="Backup round trip")
    attachment = owner.post(
        "/api/documents/" + item["id"] + "/attachments",
        files={"file": ("backup.txt", b"restored bytes")},
    ).json()
    env = {
        **os.environ,
        **{"PG" + key.upper(): value for key, value in pg_connection_options.items()},
    }
    script = Path(__file__).resolve().parents[2] / "scripts" / "backup.py"
    backup = tmp_path / "test.dump"
    destination = "kl_restore_" + secrets.token_hex(10)
    base = [sys.executable, str(script), "--source", database]
    subprocess.run([*base, "create", str(backup)], env=env, check=True)
    original = backup.read_bytes()
    assert original.startswith(b"PGDMP")
    assert subprocess.run([*base, "create", str(backup)], env=env).returncode != 0
    assert backup.read_bytes() == original
    assert (
        subprocess.run(
            [
                *base,
                "restore",
                str(backup),
                "--new-database",
                database,
            ],
            env=env,
        ).returncode
        != 0
    )
    with psycopg.connect(dbname="postgres", autocommit=True, **pg_connection_options) as admin:
        try:
            restore = [*base, "restore", str(backup), "--new-database", destination]
            subprocess.run(restore, env=env, check=True)
            assert subprocess.run(restore, env=env).returncode != 0
            with psycopg.connect(dbname=destination, **pg_connection_options) as restored:
                assert restored.execute(
                    "SELECT body FROM documents WHERE id = %s",
                    [item["id"]],
                ).fetchone() == ("Backup round trip",)
                assert restored.execute(
                    "SELECT content FROM attachments WHERE id = %s",
                    [attachment["id"]],
                ).fetchone() == (b"restored bytes",)
                assert restored.execute("SELECT count(*) FROM login_sessions").fetchone() == (0,)
                assert restored.execute("SELECT version_num FROM alembic_version").fetchone() == (
                    "0001",
                )
        finally:
            admin.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                    sql.Identifier(destination)
                )
            )
    assert owner.get("/api/documents/" + item["id"]).status_code == 200
