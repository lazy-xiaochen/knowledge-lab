import os
import secrets
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import sql

from app.core.config import Settings, get_settings
from app.core.db import get_engine
from app.main import create_app


@pytest.fixture(scope="session")
def pg_connection_options() -> dict[str, str]:
    password = os.environ.get("TEST_POSTGRES_PASSWORD")
    if not password:
        pytest.fail("Set TEST_POSTGRES_PASSWORD for a PostgreSQL test role with CREATEDB.")
    return {
        "host": os.environ.get("TEST_POSTGRES_HOST", "127.0.0.1"),
        "port": os.environ.get("TEST_POSTGRES_PORT", "5432"),
        "user": os.environ.get("TEST_POSTGRES_USER", "postgres"),
        "password": password,
    }


@pytest.fixture(scope="session")
def database(pg_connection_options) -> Iterator[str]:
    name = "kl_pytest_" + secrets.token_hex(10)
    with psycopg.connect(dbname="postgres", autocommit=True, **pg_connection_options) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            with pytest.MonkeyPatch.context() as patch:
                for key, value in pg_connection_options.items():
                    patch.setenv("POSTGRES_" + key.upper(), value)
                patch.setenv("POSTGRES_DB", name)
                patch.setenv("KL_ENV", "development")
                patch.setenv("KL_ALLOW_REGISTRATION", "true")
                patch.setenv("KL_PUBLIC_ORIGIN", "http://testserver")
                # Ordinary test runs never send data to an operator's model account.
                if os.environ.get("KL_EVAL_LIVE") != "1":
                    patch.setitem(Settings.model_config, "env_file", None)
                    for kind in ("LLM", "EMBED", "RERANK"):
                        patch.setenv(f"KL_{kind}_MODEL", "")
                        patch.setenv(f"KL_{kind}_KEY", "")
                    patch.setenv("KL_SIMILARITY", "0.5")
                    patch.setenv("KL_TOP_K", "6")
                get_settings.cache_clear()
                config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
                command.upgrade(config, "head")
                command.check(config)
                yield name
        finally:
            get_engine().dispose()
            get_engine.cache_clear()
            get_settings.cache_clear()
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


@pytest.fixture(scope="session")
def app(database) -> FastAPI:
    return create_app()


@pytest.fixture
def new_client(app):
    clients = []

    def create(*, csrf: bool = True) -> TestClient:
        headers = {"X-KL-Request": "1"} if csrf else None
        client = TestClient(
            app,
            headers=headers,
            client=("fd00::" + secrets.token_hex(2), 12100),
            raise_server_exceptions=False,
        )
        clients.append(client)
        return client

    yield create
    for client in clients:
        client.close()


@pytest.fixture
def registered(new_client):
    def register(*, login: bool = True):
        username = "test_" + secrets.token_hex(6)
        password = secrets.token_urlsafe(24)
        client = new_client()
        response = client.post(
            "/api/auth/register",
            json={
                "username": username,
                "password": password,
                "display_name": "测试账户",
            },
        )
        assert response.status_code == 201, response.text
        if not login:
            assert client.post("/api/auth/logout").status_code == 204
        return client, username, password

    return register
