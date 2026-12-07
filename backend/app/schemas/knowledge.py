from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Title = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=180,
        pattern=r"^[^\x00-\x1f\x7f]+$",
    ),
]
Name = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=100,
        pattern=r"^[^\x00-\x1f\x7f]+$",
    ),
]
TagName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=48,
        pattern=r"^[^\x00-\x1f\x7f]+$",
    ),
]
Body = Annotated[str, StringConstraints(max_length=600_000, pattern=r"^[^\x00]*$")]
Scope = Literal["active", "favorite", "recent", "archived", "trash"]
Sort = Literal["relevance", "edited", "created", "viewed", "title"]


class FolderInput(BaseModel):
    name: Name
    parent_id: UUID | None = None


class TagInput(BaseModel):
    name: TagName


class FolderOut(FolderInput):
    model_config = ConfigDict(from_attributes=True)

    id: UUID


class TagOut(TagInput):
    model_config = ConfigDict(from_attributes=True)

    id: UUID


class DocumentCreate(BaseModel):
    title: Title
    body: Body = ""
    folder_id: UUID | None = None
    tag_ids: list[UUID] = Field(default_factory=list, max_length=30)


class Revision(BaseModel):
    expected_revision: int = Field(ge=1)


class DocumentPatch(Revision):
    title: Title | None = None
    body: Body | None = None
    folder_id: UUID | None = None
    tag_ids: list[UUID] | None = Field(None, max_length=30)
    archived: bool | None = None
    favorite: bool | None = None
    pinned: bool | None = None

    @model_validator(mode="after")
    def omit_unmodified_fields(self) -> "DocumentPatch":
        if any(getattr(self, field) is None for field in self.model_fields_set - {"folder_id"}):
            raise ValueError("Only folder_id may be null")
        return self


class DocumentSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    folder_id: UUID | None
    title: str
    revision: int
    archived: bool
    favorite: bool
    pinned: bool
    created_at: datetime
    updated_at: datetime
    last_viewed_at: datetime | None
    deleted_at: datetime | None
    tag_ids: list[UUID] = Field(default_factory=list)
    snippet: str = ""


class DocumentOut(DocumentSummary):
    body: str


class DocumentPage(BaseModel):
    items: list[DocumentSummary]
    total: int
    page: int
    page_size: int


class VersionSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    revision: int
    title: str
    created_at: datetime


class VersionOut(VersionSummary):
    body: str


class Reference(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str


class Links(BaseModel):
    outbound: list[Reference]
    inbound: list[Reference]


class Edge(BaseModel):
    source: UUID
    target: UUID


class Graph(BaseModel):
    nodes: list[Reference]
    edges: list[Edge]
    truncated: bool


class AttachmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    document_id: UUID
    name: str
    mime: str
    size: int
    created_at: datetime
