from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Username = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        to_lower=True,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{2,31}$",
    ),
]
Password = Annotated[str, StringConstraints(min_length=12, max_length=256)]
DisplayName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=80,
        pattern=r"^[^\x00-\x1f\x7f]+$",
    ),
]
Theme = Literal["system", "light", "dark"]
Layout = Literal["split", "write", "read"]


class Credentials(BaseModel):
    username: Username
    password: Annotated[str, StringConstraints(min_length=1, max_length=256)]


class Register(Credentials):
    password: Password
    display_name: DisplayName


class Profile(BaseModel):
    display_name: DisplayName
    theme: Theme
    editor_layout: Layout
    autosave_seconds: int = Field(ge=0, le=60)


class UserOut(Profile):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    username: str


class PasswordChange(BaseModel):
    current_password: Annotated[str, StringConstraints(min_length=1, max_length=256)]
    new_password: Password
