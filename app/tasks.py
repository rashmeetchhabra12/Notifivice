import logging
import uuid

from celery import Task
from sqlalchemy import select

from app.celery_app import celery_app
from app.config import settings
from app.database import SessionLocal
from app.models import Channel, DeliveryStatus, NotificationDelivery, OutboxEvent, Priority, utcnow
from app.providers import ProviderError, providers
from app.services import recompute_notification_status

logger = logging.getLogger(__name__)
PRIORITY_MAP = {
    Priority.critical.value: 0,
    Priority.high.value: 2,
    Priority.normal.value: 5,
    Priority.low.value: 9,
}


@celery_app.task(name="app.tasks.publish_outbox")
def publish_outbox() -> int:
    published = 0
    with SessionLocal() as db:
        events = list(
            db.scalars(
                select(OutboxEvent)
                .where(OutboxEvent.published_at.is_(None))
                .order_by(OutboxEvent.created_at)
                .limit(settings.outbox_batch_size)
                .with_for_update(skip_locked=True)
            )
        )
        for event in events:
            try:
                deliver_notification.apply_async(
                    args=[event.payload["delivery_id"]],
                    priority=PRIORITY_MAP[event.payload["priority"]],
                )
                event.published_at = utcnow()
                published += 1
            except Exception:
                event.attempts += 1
                logger.exception("outbox_publish_failed", extra={"event_id": str(event.id)})
        db.commit()
    return published


@celery_app.task(
    bind=True,
    name="app.tasks.deliver_notification",
    autoretry_for=(ProviderError,),
    retry_backoff=True,
    retry_backoff_max=60,
    retry_jitter=True,
    max_retries=3,
)
def deliver_notification(self: Task, delivery_id: str) -> None:
    with SessionLocal() as db:
        delivery = db.scalar(
            select(NotificationDelivery)
            .where(NotificationDelivery.id == uuid.UUID(delivery_id))
            .with_for_update()
        )
        if delivery is None or delivery.status == DeliveryStatus.delivered.value:
            return
        delivery.attempts += 1
        try:
            result = providers[Channel(delivery.channel)].send(delivery.notification)
            delivery.status = DeliveryStatus.sent.value
            delivery.sent_at = utcnow()
            delivery.provider_message_id = result.message_id
            if result.delivered:
                delivery.status = DeliveryStatus.delivered.value
                delivery.delivered_at = utcnow()
            delivery.last_error = None
            recompute_notification_status(db, delivery.notification_id)
            db.commit()
            logger.info("notification_delivered", extra={"delivery_id": delivery_id})
        except ProviderError as exc:
            delivery.last_error = str(exc)
            if self.request.retries >= self.max_retries:
                delivery.status = DeliveryStatus.failed.value
            recompute_notification_status(db, delivery.notification_id)
            db.commit()
            logger.warning(
                "notification_delivery_failed",
                extra={"delivery_id": delivery_id, "attempt": delivery.attempts},
            )
            raise
