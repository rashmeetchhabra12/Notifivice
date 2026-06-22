import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Channel, Notification, Template, UserPreference
from app.rate_limit import rate_limiter
from app.schemas import (
    NotificationCreate,
    NotificationResponse,
    PreferenceResponse,
    PreferenceUpdate,
    TemplateCreate,
    TemplateResponse,
)
from app.services import create_notification
from app.tasks import publish_outbox

logger = logging.getLogger(__name__)
router = APIRouter()
DbSession = Annotated[Session, Depends(get_db)]
IdempotencyKey = Annotated[str, Header(min_length=1, max_length=255, alias="Idempotency-Key")]


@router.post(
    "/notifications",
    response_model=NotificationResponse,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["notifications"],
)
def send_notification(
    payload: NotificationCreate,
    response: Response,
    idempotency_key: IdempotencyKey,
    db: DbSession,
) -> Notification:
    rate_limiter.check(payload.user_id)
    notification, created = create_notification(db, payload, idempotency_key)
    if not created:
        response.status_code = status.HTTP_200_OK
    else:
        try:
            publish_outbox.delay()
        except Exception:
            # The periodic outbox dispatcher will pick this up when Redis recovers.
            logger.exception("immediate_outbox_dispatch_failed")
    return notification


@router.get(
    "/notifications/{notification_id}",
    response_model=NotificationResponse,
    tags=["notifications"],
)
def get_notification(notification_id: uuid.UUID, db: DbSession) -> Notification:
    notification = db.get(Notification, notification_id)
    if notification is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found")
    return notification


@router.get(
    "/users/{user_id}/notifications",
    response_model=list[NotificationResponse],
    tags=["notifications"],
)
def get_user_notifications(
    user_id: str,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[Notification]:
    return list(
        db.scalars(
            select(Notification)
            .where(Notification.user_id == user_id)
            .order_by(Notification.created_at.desc())
            .offset(offset)
            .limit(limit)
        )
    )


@router.post(
    "/users/{user_id}/preferences",
    response_model=PreferenceResponse,
    tags=["preferences"],
)
def set_preferences(user_id: str, payload: PreferenceUpdate, db: DbSession) -> PreferenceResponse:
    current = {
        Channel(row.channel): row
        for row in db.scalars(select(UserPreference).where(UserPreference.user_id == user_id))
    }
    for channel, enabled in payload.channels.items():
        if channel in current:
            current[channel].enabled = enabled
        else:
            db.add(UserPreference(user_id=user_id, channel=channel.value, enabled=enabled))
    db.commit()
    stored = {
        Channel(row.channel): row.enabled
        for row in db.scalars(select(UserPreference).where(UserPreference.user_id == user_id))
    }
    # Unset channels default to enabled.
    return PreferenceResponse(
        user_id=user_id,
        channels={channel: stored.get(channel, True) for channel in Channel},
    )


@router.get(
    "/users/{user_id}/preferences",
    response_model=PreferenceResponse,
    tags=["preferences"],
)
def get_preferences(user_id: str, db: DbSession) -> PreferenceResponse:
    stored = {
        Channel(row.channel): row.enabled
        for row in db.scalars(select(UserPreference).where(UserPreference.user_id == user_id))
    }
    return PreferenceResponse(
        user_id=user_id,
        channels={channel: stored.get(channel, True) for channel in Channel},
    )


@router.post(
    "/templates",
    response_model=TemplateResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["templates"],
)
def create_template(payload: TemplateCreate, db: DbSession) -> Template:
    if db.scalar(select(Template).where(Template.name == payload.name)):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Template name already exists"
        )
    template = Template(**payload.model_dump())
    db.add(template)
    db.commit()
    db.refresh(template)
    return template


@router.get("/templates", response_model=list[TemplateResponse], tags=["templates"])
def list_templates(db: DbSession) -> list[Template]:
    return list(db.scalars(select(Template).order_by(Template.name)))
