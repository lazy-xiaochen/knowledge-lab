from datetime import datetime, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Query
from sqlalchemy import Date, cast, func, select

from app.api.deps import Config, CurrentUser, Db
from app.core.errors import Problem
from app.models.knowledge import Attachment, Document, Folder, Tag, Version
from app.schemas.knowledge import Reference

router = APIRouter(tags=["statistics"])


@router.get("/stats")
def statistics(
    db: Db,
    user: CurrentUser,
    config: Config,
    timezone: Annotated[str, Query(max_length=64, pattern=r"^[A-Za-z0-9_+/-]+$")] = "UTC",
):
    try:
        zone = ZoneInfo(timezone)
    except (ValueError, ZoneInfoNotFoundError) as error:
        raise Problem(422, "invalid_timezone", "时区无效") from error
    today = datetime.now(zone).date()
    start = today - timedelta(days=181)
    visible = (Document.owner_id == user.id, Document.deleted_at.is_(None))
    created_day = cast(func.timezone(timezone, Document.created_at), Date)
    edited_day = cast(func.timezone(timezone, Version.created_at), Date)
    created = dict(
        db.execute(
            select(created_day, func.count())
            .where(
                *visible,
                created_day >= start,
            )
            .group_by(created_day)
        ).all()
    )
    edited = dict(
        db.execute(
            select(edited_day, func.count())
            .where(
                Version.owner_id == user.id,
                edited_day >= start,
            )
            .group_by(edited_day)
        ).all()
    )
    total = db.scalar(select(func.count()).select_from(Document).where(*visible)) or 0
    cumulative = total - sum(created.values())
    activity = []
    for offset in range(182):
        day = start + timedelta(days=offset)
        cumulative += created.get(day, 0)
        activity.append({"date": day, "edits": edited.get(day, 0), "accumulated": cumulative})
    distribution = db.execute(
        select(Folder.id, Folder.name, func.count(Document.id))
        .select_from(
            Document,
        )
        .outerjoin(Folder, (Folder.id == Document.folder_id) & (Folder.owner_id == user.id))
        .where(*visible)
        .group_by(Folder.id, Folder.name)
        .order_by(func.count(Document.id).desc())
    ).all()
    recent_edits = db.execute(
        select(Document.id, Document.title, Document.updated_at)
        .where(*visible)
        .order_by(Document.updated_at.desc())
        .limit(8)
    ).all()
    recent_views = db.execute(
        select(Document.id, Document.title, Document.last_viewed_at)
        .where(*visible, Document.last_viewed_at.is_not(None))
        .order_by(Document.last_viewed_at.desc())
        .limit(8)
    ).all()
    storage = db.scalar(
        select(func.coalesce(func.sum(Attachment.size), 0)).where(Attachment.owner_id == user.id)
    )
    return {
        "documents": total,
        "folders": db.scalar(
            select(func.count()).select_from(Folder).where(Folder.owner_id == user.id)
        ),
        "tags": db.scalar(select(func.count()).select_from(Tag).where(Tag.owner_id == user.id)),
        "attachment_bytes": int(storage),
        "storage_limit": config.kl_storage_max_bytes,
        "distribution": [
            {"id": item.id, "name": item.name or "根目录", "count": item[2]}
            for item in distribution
        ],
        "activity": activity,
        "recent_edits": [
            {**Reference.model_validate(row).model_dump(), "at": row.updated_at}
            for row in recent_edits
        ],
        "recent_views": [
            {**Reference.model_validate(row).model_dump(), "at": row.last_viewed_at}
            for row in recent_views
        ],
    }
