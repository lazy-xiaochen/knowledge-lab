from datetime import timedelta
from functools import lru_cache
from hashlib import sha256
from secrets import token_urlsafe

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import Problem, conflict
from app.models.accounts import LoginSession, RateBucket, User
from app.models.base import now
from app.schemas.accounts import Register

hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4)
WINDOW_SECONDS = 900


def digest(secret: str) -> str:
    return sha256(secret.encode()).hexdigest()


@lru_cache
def dummy_hash() -> str:
    return hasher.hash(token_urlsafe(32))


def verify(encoded: str, password: str) -> bool:
    try:
        return hasher.verify(encoded, password)
    except VerificationError:
        return False


def throttle(db: Session, limits: dict[str, int]) -> None:
    window = int(now().timestamp()) // WINDOW_SECONDS
    blocked = False
    for scope, limit in sorted(limits.items()):
        statement = insert(RateBucket).values(key=digest(scope), window=window, attempts=1)
        statement = statement.on_conflict_do_update(
            index_elements=[RateBucket.key, RateBucket.window],
            set_={"attempts": RateBucket.attempts + 1},
            where=RateBucket.attempts <= limit,
        ).returning(RateBucket.attempts)
        attempts = db.scalar(statement)
        blocked = blocked or attempts is None or attempts > limit
    db.execute(delete(RateBucket).where(RateBucket.window < window - 2))
    db.commit()
    if blocked:
        raise Problem(429, "rate_limited", "请求过于频繁，请稍后重试")


def register(db: Session, payload: Register) -> User:
    user = User(
        username=payload.username,
        display_name=payload.display_name,
        password_hash=hasher.hash(payload.password),
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError as error:
        db.rollback()
        if getattr(error.orig.diag, "constraint_name", None) == "uq_users_username":
            raise conflict("用户名已被使用", "username_taken") from None
        raise
    return user


def authenticate(db: Session, username: str, password: str) -> User:
    user = db.scalar(select(User).where(User.username == username).with_for_update())
    if not verify(user.password_hash if user else dummy_hash(), password) or user is None:
        raise Problem(401, "invalid_credentials", "用户名或密码错误")
    if hasher.check_needs_rehash(user.password_hash):
        user.password_hash = hasher.hash(password)
    return user


def issue(db: Session, user: User, hours: int) -> str:
    # Expired rows can be reaped without locking other users' active sessions.
    db.execute(
        delete(LoginSession).where(
            LoginSession.user_id == user.id,
            LoginSession.expires_at <= now(),
        )
    )
    token = token_urlsafe(32)
    db.add(
        LoginSession(
            digest=digest(token),
            user_id=user.id,
            expires_at=now() + timedelta(hours=hours),
        )
    )
    db.commit()
    return token


def replace_password(db: Session, user: User, current: str, new: str) -> None:
    if not verify(user.password_hash, current):
        raise Problem(400, "invalid_password", "当前密码错误")
    user.password_hash = hasher.hash(new)
    db.execute(delete(LoginSession).where(LoginSession.user_id == user.id))
    db.commit()
