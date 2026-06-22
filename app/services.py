import hashlib
import json
import uuid

from fastapi import HTTPException, status
from jinja2 import StrictUndefined, TemplateError
from jinja2 import Template as JinjaTemplate
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    Channel,
    DeliveryStatus,
    Notification,
    NotificationDelivery,
    OutboxEvent,
    Template,
    UserPreference,
)
from app.schemas import NotificationCreate


def request_fingerprint(payload: NotificationCreate) -> str:
    raw = json.dumps(payload.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def render_content(db: Session, payload: NotificationCreate) -> tuple[str | None, str]:
    if payload.template_id is None:
        return payload.subject, payload.body or ""
    template = db.get(Template, payload.template_id)
    if template is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")
    try:
        body = JinjaTemplate(template.body, undefined=StrictUndefined).render(**payload.variables)
        subject = (
            JinjaTemplate(template.subject, undefined=StrictUndefined).render(**payload.variables)
            if template.subject
            else payload.subject
        )
    except TemplateError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Template rendering failed: {exc}",
        ) from exc
    return subject, body


def enabled_channels(db: Session, user_id: str, requested: list[Channel]) -> list[Channel]:
    preferences = {
        Channel(row.channel): row.enabled
        for row in db.scalars(
            select(UserPreference).where(
                UserPreference.user_id == user_id,
                UserPreference.channel.in_([channel.value for channel in requested]),
            )
        )
    }
    return [channel for channel in requested if preferences.get(channel, True)]


def create_notification(
    db: Session, payload: NotificationCreate, idempotency_key: str
) -> tuple[Notification, bool]:
    fingerprint = request_fingerprint(payload)
    existing = db.scalar(
        select(Notification).where(Notification.idempotency_key == idempotency_key)
    )
    if existing:
        if existing.request_hash != fingerprint:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Idempotency key was already used with a different request",
            )
        return existing, False

    channels = enabled_channels(db, payload.user_id, payload.channels)
    if not channels:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="All requested channels are disabled by user preferences",
        )
    subject, body = render_content(db, payload)
    notification = Notification(
        user_id=payload.user_id,
        idempotency_key=idempotency_key,
        request_hash=fingerprint,
        priority=payload.priority.value,
        subject=subject,
        body=body,
        template_id=payload.template_id,
        variables=payload.variables,
        deliveries=[NotificationDelivery(channel=channel.value) for channel in channels],
    )
    db.add(notification)
    db.flush()
    for delivery in notification.deliveries:
        db.add(
            OutboxEvent(
                event_type="notification.delivery.requested",
                payload={"delivery_id": str(delivery.id), "priority": payload.priority.value},
            )
        )
    try:
        db.commit()
    except IntegrityError as exc:
        # A concurrent request may have inserted the same idempotency key after our lookup.
        db.rollback()
        existing = db.scalar(
            select(Notification).where(Notification.idempotency_key == idempotency_key)
        )
        if existing is None:
            raise
        if existing.request_hash != fingerprint:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Idempotency key was already used with a different request",
            ) from exc
        return existing, False
    db.refresh(notification)
    return notification, True


def recompute_notification_status(db: Session, notification_id: uuid.UUID) -> None:
    # Channel workers run concurrently. Serializing the aggregate update on the
    # parent row ensures the last worker sees every previously committed delivery.
    notification = db.scalar(
        select(Notification)
        .where(Notification.id == notification_id)
        .with_for_update()
    )
    if notification is None:
        return
    db.flush()
    statuses = set(
        db.scalars(
            select(NotificationDelivery.status).where(
                NotificationDelivery.notification_id == notification_id
            )
        )
    )
    if statuses == {DeliveryStatus.delivered.value}:
        notification.status = DeliveryStatus.delivered.value
    elif DeliveryStatus.pending.value in statuses:
        notification.status = DeliveryStatus.pending.value
    elif DeliveryStatus.sent.value in statuses:
        notification.status = DeliveryStatus.sent.value
    elif statuses == {DeliveryStatus.failed.value}:
        notification.status = DeliveryStatus.failed.value
    else:
        # A multi-channel notification with a terminal partial failure is considered failed.
        notification.status = DeliveryStatus.failed.value
