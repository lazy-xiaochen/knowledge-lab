import re
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.errors import Problem
from app.models.accounts import LoginSession, User
from app.models.base import now
from app.services.accounts import digest

Db = Annotated[Session, Depends(get_db)]
Config = Annotated[Settings, Depends(get_settings)]
READ_METHODS = {"GET", "HEAD", "OPTIONS"}


def browser_request(request: Request, config: Config) -> None:
    if request.method in READ_METHODS:
        return
    origin = request.headers.get("origin")
    if request.headers.get("x-kl-request") != "1" or (
        origin is not None and origin not in config.allowed_origins
    ):
        raise Problem(403, "csrf", "请求来源未获授权")


def cookie_name(config: Settings) -> str:
    return "__Host-kl_session" if config.production else "kl_session"


def require_user(request: Request, db: Db, config: Config) -> User:
    cookie = request.cookies.get(cookie_name(config), "")
    unauthorized = Problem(401, "unauthorized", "请登录，或重新登录以继续")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", cookie):
        raise unauthorized
    key = digest(cookie)
    user_id = db.scalar(
        select(LoginSession.user_id).where(
            LoginSession.digest == key,
            LoginSession.expires_at > now(),
        )
    )
    if user_id is None:
        raise unauthorized
    statement = select(User).where(User.id == user_id)
    if request.method not in READ_METHODS:
        # Serialize one owner's mutations to protect folder moves, quota, and revisions.
        statement = statement.with_for_update()
    user = db.scalar(statement)
    if user is None or (
        request.method not in READ_METHODS
        and db.scalar(
            select(LoginSession.digest).where(
                LoginSession.digest == key,
                LoginSession.expires_at > now(),
            )
        )
        is None
    ):
        raise unauthorized
    return user


CurrentUser = Annotated[User, Depends(require_user)]
