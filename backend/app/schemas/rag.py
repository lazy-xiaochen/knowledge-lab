from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

from app.schemas.knowledge import Name

DIRECT_MODES = ("chat", "reason")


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
    mode: Literal["keyword", "vector", "hybrid", "rerank", "chat", "reason"] = "hybrid"
    regenerate: UUID | None = None
    continue_from: UUID | None = None
    web_query: (
        Annotated[
            str,
            StringConstraints(
                strip_whitespace=True, min_length=1, max_length=128, pattern=r"^[^\x00-\x1f\x7f]+$"
            ),
        ]
        | None
    ) = None

    @property
    def direct(self) -> bool:
        return self.mode in DIRECT_MODES

    @model_validator(mode="after")
    def validate_scope(self):
        if self.direct and (self.document or self.folder or self.tag):
            raise ValueError("对话和推理不使用知识库范围")
        if self.web_query and (self.continue_from or self.regenerate):
            raise ValueError("联网搜索必须作为新问题提交")
        if self.continue_from and (self.regenerate or self.document or self.folder or self.tag):
            raise ValueError("续写只能使用原回答的资料")
        return self


class CreateChat(BaseModel):
    title: Name = "新对话"


class WebImport(BaseModel):
    url: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1800)]
    folder: UUID | None = None
