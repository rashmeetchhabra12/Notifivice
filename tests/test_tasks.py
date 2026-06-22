import pytest
from sqlalchemy import select

from app.database import SessionLocal
from app.models import Channel, DeliveryStatus, NotificationDelivery, OutboxEvent
from app.providers import ProviderError, providers
from app.schemas import NotificationCreate
from app.services import create_notification
from app.tasks import PRIORITY_MAP, deliver_notification, publish_outbox


def create_delivery() -> NotificationDelivery:
    with SessionLocal() as db:
        notification, _ = create_notification(
            db,
            NotificationCreate(user_id="worker-user", channels=["email"], body="Hello"),
            "worker-key",
        )
        return notification.deliveries[0]


def test_priority_mapping_orders_critical_before_low():
    assert PRIORITY_MAP["critical"] < PRIORITY_MAP["high"]
    assert PRIORITY_MAP["high"] < PRIORITY_MAP["normal"]
    assert PRIORITY_MAP["normal"] < PRIORITY_MAP["low"]


def test_outbox_dispatches_and_marks_event_published(monkeypatch):
    create_delivery()
    queued = []
    monkeypatch.setattr(
        "app.tasks.deliver_notification.apply_async",
        lambda args, priority: queued.append((args, priority)),
    )

    assert publish_outbox() == 1
    assert len(queued) == 1

    with SessionLocal() as db:
        event = db.scalar(select(OutboxEvent))
        assert event is not None
        assert event.published_at is not None


def test_worker_delivers_and_updates_channel_and_overall_status():
    delivery = create_delivery()

    deliver_notification(str(delivery.id))
    # Redelivery can happen with at-least-once queues; it must not call the provider twice.
    deliver_notification(str(delivery.id))

    with SessionLocal() as db:
        stored = db.get(NotificationDelivery, delivery.id)
        assert stored is not None
        assert stored.status == DeliveryStatus.delivered.value
        assert stored.attempts == 1
        assert stored.provider_message_id.startswith("mock-email-")
        assert stored.notification.status == DeliveryStatus.delivered.value


def test_worker_marks_delivery_failed_after_retry_limit(monkeypatch):
    delivery = create_delivery()

    def fail(_notification):
        raise ProviderError("provider unavailable")

    monkeypatch.setattr(providers[Channel(delivery.channel)], "send", fail)

    assert deliver_notification.max_retries == 3
    deliver_notification.push_request(retries=3)
    try:
        with pytest.raises(ProviderError, match="provider unavailable"):
            deliver_notification._orig_run(str(delivery.id))
    finally:
        deliver_notification.pop_request()

    with SessionLocal() as db:
        stored = db.get(NotificationDelivery, delivery.id)
        assert stored is not None
        assert stored.status == DeliveryStatus.failed.value
        assert stored.last_error == "provider unavailable"
