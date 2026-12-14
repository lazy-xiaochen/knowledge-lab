import logging
import threading
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api import accounts, attachments, catalog, documents, rag, stats, transfer
from app.api.deps import browser_request
from app.core.config import get_settings
from app.core.db import get_engine
from app.core.errors import Problem
from app.rag.indexing import worker
from app.services.accounts import dummy_hash

log = logging.getLogger("uvicorn.error")
MAX_HTTP_BODY = 24 * 1024 * 1024


def error_response(status: int, code: str, message: str) -> JSONResponse:
    headers = {"Retry-After": "900"} if status == 429 else None
    return JSONResponse({"error": {"code": code, "message": message}}, status, headers=headers)


class RequestBoundary:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        request_id = uuid4().hex
        received = 0
        started = False

        async def bounded_receive() -> Message:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > MAX_HTTP_BODY:
                raise HTTPException(413)
            return message

        async def send_headers(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                message["headers"].extend(
                    [
                        (b"x-request-id", request_id.encode()),
                        (b"x-content-type-options", b"nosniff"),
                        (b"referrer-policy", b"no-referrer"),
                        (b"cache-control", b"no-store"),
                    ]
                )
            await send(message)

        try:
            length = request.headers.get("content-length")
            if length is not None and (not length.isdecimal() or len(length) > 12):
                await error_response(400, "invalid_length", "请求长度无效")(
                    scope, receive, send_headers
                )
            elif length is not None and int(length) > MAX_HTTP_BODY:
                await error_response(413, "request_too_large", "请求体过大")(
                    scope, receive, send_headers
                )
            else:
                await self.app(scope, bounded_receive, send_headers)
        except Exception as error:
            log.error("request failed id=%s kind=%s", request_id, type(error).__name__)
            if not started:
                status = 503 if isinstance(error, OperationalError) else 500
                await error_response(status, "server_error", "服务暂时无法完成请求")(
                    scope,
                    receive,
                    send_headers,
                )
            else:
                await send({"type": "http.response.body", "body": b"", "more_body": False})


def create_app() -> FastAPI:
    config = get_settings()
    # Precompute the dummy password hash so missing users follow the same login path.
    dummy_hash()

    @asynccontextmanager
    async def lifespan(_app):
        stop = threading.Event()
        thread = threading.Thread(target=worker, args=(config, stop), daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join(timeout=2)

    app = FastAPI(
        lifespan=lifespan,
        title="Knowledge Lab",
        version="0.1.0",
        docs_url=None,
        openapi_url="/api/openapi.json",
        redoc_url=None,
        swagger_ui_oauth2_redirect_url=None,
        dependencies=[Depends(browser_request)],
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=sorted(config.allowed_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "X-KL-Request"],
        expose_headers=["X-Request-Id"],
    )
    app.add_middleware(RequestBoundary)

    @app.exception_handler(Problem)
    async def domain_problem(_request: Request, error: Problem) -> JSONResponse:
        return error_response(error.status, error.code, error.message)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, _error: RequestValidationError) -> JSONResponse:
        return error_response(422, "validation_error", "请求参数格式、长度或取值无效")

    @app.exception_handler(HTTPException)
    async def http_problem(_request: Request, error: HTTPException) -> JSONResponse:
        reasons = {
            400: ("bad_request", "请求无法解析"),
            404: ("not_found", "资源不存在"),
            405: ("method_not_allowed", "请求方法不受支持"),
            413: ("request_too_large", "请求体过大"),
        }
        code, message = reasons.get(error.status_code, ("http_error", "请求失败"))
        response = error_response(error.status_code, code, message)
        if error.headers:
            response.headers.update(error.headers)
        return response

    @app.get("/api/docs", include_in_schema=False, response_class=HTMLResponse)
    def swagger():
        return """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Knowledge Lab API</title>
<link rel="stylesheet" href="/swagger-assets/swagger-ui.css">
<script defer src="/swagger-assets/swagger-ui-bundle.js"></script>
<script defer src="/swagger-assets/init.js"></script></head>
<body><main id="swagger-ui"></main></body></html>"""

    @app.get("/api/health", tags=["system"])
    def health():
        try:
            with get_engine().connect() as connection:
                connection.execute(text("SELECT 1 FROM users LIMIT 1"))
        except Exception as error:
            log.warning("health check failed kind=%s", type(error).__name__)
            return error_response(503, "db_unavailable", "数据库不可用或迁移未完成")
        return {"status": "ok", "database": "ready"}

    for router in (
        accounts.router,
        catalog.router,
        documents.router,
        attachments.router,
        stats.router,
        transfer.router,
        rag.router,
    ):
        app.include_router(router, prefix="/api")
    return app
