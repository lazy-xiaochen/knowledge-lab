from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints

from app.schemas.knowledge import Name


class Scope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document: UUID | None = None
    folder: UUID | None = None
    tag: UUID | None = None


class IndexAction(Scope):
    action: Literal["add", "rebuild", "remove"]
    all_documents: bool = False


class Ask(Scope):
    question: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=1500, pattern=r"^[^\x00]*$"
        ),
    ]
    mode: Literal["keyword", "vector", "hybrid", "rerank"] = "hybrid"
    regenerate: UUID | None = None


class CreateChat(BaseModel):
    title: Name = "新对话"


class WebImport(BaseModel):
    url: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1800)]
    folder: UUID | None = None
