from celery import Celery

from app.config import settings

celery_app = Celery("notification_service", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_transport_options={
        "visibility_timeout": 3600,
        "priority_steps": list(range(10)),
        "queue_order_strategy": "priority",
    },
    beat_schedule={"publish-outbox": {"task": "app.tasks.publish_outbox", "schedule": 5.0}},
    timezone="UTC",
)
celery_app.autodiscover_tasks(["app"])
