from fastapi import APIRouter, Request, Response
from sqlalchemy import delete

from app.api.deps import Config, CurrentUser, Db, cookie_name
from app.core.errors import Problem
from app.models.accounts import LoginSession
from app.schemas.accounts import Credentials, PasswordChange, Profile, Register, UserOut
from app.services import accounts

router = APIRouter(prefix="/auth", tags=["accounts"])


def client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def set_session(response: Response, config: Config, token: str) -> None:
    response.set_cookie(
        key=cookie_name(config),
        value=token,
        httponly=True,
        secure=config.production,
        samesite="lax",
        max_age=config.kl_session_hours * 3600,
        path="/",
    )


def clear_session(response: Response, config: Config) -> None:
    response.delete_cookie(
        cookie_name(config),
        path="/",
        secure=config.production,
        httponly=True,
        samesite="lax",
    )


@router.get("/config")
def auth_config(config: Config) -> dict[str, bool | int]:
    return {
        "registration_open": config.kl_allow_registration,
        "upload_max_bytes": config.kl_upload_max_bytes,
        "storage_max_bytes": config.kl_storage_max_bytes,
    }


@router.post("/register", status_code=201, response_model=UserOut)
def register(payload: Register, request: Request, response: Response, db: Db, config: Config):
    if not config.kl_allow_registration:
        raise Problem(403, "registration_closed", "当前实例已关闭公开注册")
    accounts.throttle(db, {f"reg/ip/{client_key(request)}": 12})
    user = accounts.register(db, payload)
    set_session(response, config, accounts.issue(db, user, config.kl_session_hours))
    return user


@router.post("/login", response_model=UserOut)
def login(payload: Credentials, request: Request, response: Response, db: Db, config: Config):
    accounts.throttle(
        db,
        {
            f"login/ip/{client_key(request)}": 60,
            f"login/user/{payload.username}": 20,
        },
    )
    user = accounts.authenticate(db, payload.username, payload.password)
    old = request.cookies.get(cookie_name(config))
    if old and len(old) == 43:
        db.execute(
            delete(LoginSession).where(
                LoginSession.digest == accounts.digest(old),
                LoginSession.user_id == user.id,
            )
        )
    set_session(response, config, accounts.issue(db, user, config.kl_session_hours))
    return user


@router.post("/logout", status_code=204)
def logout(request: Request, db: Db, config: Config, user: CurrentUser):
    key = accounts.digest(request.cookies[cookie_name(config)])
    db.execute(
        delete(LoginSession).where(LoginSession.digest == key, LoginSession.user_id == user.id)
    )
    db.commit()
    response = Response(status_code=204)
    clear_session(response, config)
    return response


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser):
    return user


@router.put("/me", response_model=UserOut)
def profile(payload: Profile, user: CurrentUser, db: Db):
    for key, value in payload.model_dump().items():
        setattr(user, key, value)
    db.commit()
    return user


@router.put("/password", status_code=204)
def password(payload: PasswordChange, user: CurrentUser, db: Db, config: Config):
    accounts.replace_password(db, user, payload.current_password, payload.new_password)
    response = Response(status_code=204)
    clear_session(response, config)
    return response
