from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_engine
from app.main import create_app
from app.models.accounts import LoginSession, User
from app.models.base import now


def test_registration_login_logout_and_password_rotation(registered, new_client):
    client, username, password = registered(login=False)
    response = client.post(
        "/api/auth/login", json={"username": username.upper(), "password": password}
    )
    assert response.status_code == 200, response.text
    assert "httponly" in response.headers["set-cookie"].lower()
    assert "samesite=lax" in response.headers["set-cookie"].lower()
    assert "password" not in response.json()
    with Session(get_engine()) as db:
        user = db.scalar(select(User).where(User.username == username))
        assert user.password_hash.startswith("$argon2id$")
        assert password not in user.password_hash
        session = db.scalar(select(LoginSession).where(LoginSession.user_id == user.id))
        assert session.digest != client.cookies.get("kl_session")

    second = new_client()
    assert (
        second.post(
            "/api/auth/login", json={"username": username, "password": password}
        ).status_code
        == 200
    )
    new_password = password + "-rotated"
    assert (
        client.put(
            "/api/auth/password",
            json={
                "current_password": password,
                "new_password": new_password,
            },
        ).status_code
        == 204
    )
    assert second.get("/api/auth/me").status_code == 401
    assert (
        client.post(
            "/api/auth/login", json={"username": username, "password": password}
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/auth/login", json={"username": username, "password": new_password}
        ).status_code
        == 200
    )
    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/auth/me").status_code == 401


def test_expired_session_and_validated_profile(registered):
    client, _, _ = registered()
    response = client.put(
        "/api/auth/me",
        json={
            "display_name": "中文名称",
            "theme": "dark",
            "editor_layout": "read",
            "autosave_seconds": 0,
        },
    )
    assert response.status_code == 200, response.text
    assert client.get("/api/auth/me").json()["theme"] == "dark"
    user_id = response.json()["id"]
    with Session(get_engine()) as db:
        db.execute(
            update(LoginSession)
            .where(LoginSession.user_id == user_id)
            .values(expires_at=now() - timedelta(seconds=1))
        )
        db.commit()
    assert client.get("/api/auth/me").status_code == 401


def test_csrf_rejects_missing_header_and_foreign_origin(registered, new_client):
    client, _, _ = registered()
    data = {"title": "Blocked by CSRF"}
    assert (
        client.post(
            "/api/documents", json=data, headers={"Origin": "https://untrusted.example"}
        ).status_code
        == 403
    )
    child = new_client(csrf=False)
    child.cookies.update(client.cookies)
    assert child.post("/api/documents", json=data).status_code == 403
    assert child.get("/api/documents").json()["total"] == 0


def test_login_throttle_is_persisted_in_postgres(registered):
    client, username, _ = registered(login=False)
    for _ in range(20):
        response = client.post("/api/auth/login", json={"username": username, "password": "wrong"})
        assert response.status_code == 401
    response = client.post("/api/auth/login", json={"username": username, "password": "wrong"})
    assert response.status_code == 429
    assert response.headers["retry-after"] == "900"


def test_production_cookie_and_closed_registration(registered, monkeypatch):
    _, username, password = registered(login=False)
    monkeypatch.setenv("KL_ENV", "production")
    monkeypatch.setenv("KL_PUBLIC_ORIGIN", "https://lab.example")
    monkeypatch.setenv("KL_ALLOW_REGISTRATION", "false")
    get_settings.cache_clear()
    try:
        with TestClient(
            create_app(), base_url="https://lab.example", headers={"X-KL-Request": "1"}
        ) as client:
            assert (
                client.post(
                    "/api/auth/register",
                    json={
                        "username": "another",
                        "password": password,
                        "display_name": "Another",
                    },
                ).status_code
                == 403
            )
            response = client.post(
                "/api/auth/login", json={"username": username, "password": password}
            )
            assert response.status_code == 200, response.text
            assert "__Host-kl_session=" in response.headers["set-cookie"]
            assert "Secure" in response.headers["set-cookie"]
            assert client.get("/api/auth/me").status_code == 200
    finally:
        get_settings.cache_clear()
