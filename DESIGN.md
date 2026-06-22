# Notification Service Design

## Architecture

```text
Client
  | REST + Idempotency-Key
  v
FastAPI ----- Redis (rate-limit counters)
  |
  | one database transaction
  v
PostgreSQL: notification + channel deliveries + outbox events
  |
  | outbox dispatcher (immediate trigger + periodic recovery)
  v
Redis/Celery priority queue
  |
  +-- Email worker -- Mock email provider
  +-- SMS worker   -- Mock SMS provider
  +-- Push worker  -- Mock push provider
            |
            +-- delivery status and attempts --> PostgreSQL
```

The API commits the notification, one delivery record per enabled channel, and corresponding outbox events in the same transaction. It then prompts the dispatcher. If Redis is unavailable at that exact moment, Celery Beat retries unpublished events periodically. Workers acknowledge only after processing and use late acknowledgement so a worker crash returns work to the queue.

## Data model

- `notifications`: request-level state, rendered content, priority, globally unique idempotency key, and request fingerprint.
- `notification_deliveries`: one row per requested and enabled channel; status, attempts, timestamps, provider ID, and last error. `(notification_id, channel)` is unique.
- `user_preferences`: opt-in state uniquely keyed by `(user_id, channel)`.
- `templates`: named subject/body templates. Notifications store rendered content so historical delivery does not change when a template changes.
- `outbox_events`: durable unpublished delivery intents. `published_at IS NULL` identifies pending work.

UUID primary keys avoid coordination across horizontally scaled instances. Common lookup and dispatcher fields are indexed.

## Failure handling

- Provider failures retry up to three times with exponential backoff and jitter.
- Exhausted attempts mark that channel as `failed` while retaining the error.
- Celery uses late acknowledgement and rejects work when a worker process is lost.
- Workers lock a delivery row before sending. If the broker redelivers the same task, an already completed delivery is not sent again.
- The transactional outbox closes the database/broker dual-write gap.
- An idempotency key maps to a request fingerprint. Exact replays return the original result; conflicting reuse is rejected.
- Strict template rendering rejects missing variables before queueing.
- Structured JSON logs carry notification or delivery identifiers for correlation.

A production outbox dispatcher should also reclaim events whose broker publication is uncertain. Provider APIs should receive the delivery UUID as their own idempotency key where supported.

## Scaling beyond 1,000 notifications/second

API instances and Celery workers are stateless and can scale horizontally. PostgreSQL connection pooling, Redis clustering, batching outbox reads with `SKIP LOCKED`, and separate worker pools per channel allow independent scaling. Priority-aware workers use prefetch `1` so large batches of low-priority tasks are not reserved ahead of critical work.

At larger scale, partition `notifications` and `notification_deliveries` by creation time, archive old payloads, use read replicas for status queries, and shard rate-limit keys and queues. Provider-specific concurrency limits and circuit breakers would protect dependencies.

## Trade-offs

- Celery with Redis is operationally simple for this assignment. RabbitMQ or a managed queue would offer stronger broker semantics for a large production deployment.
- Overall notification status is intentionally coarse; the delivery rows are authoritative for partial outcomes.
- The fixed-hour rate-limit window is inexpensive and distributed but can allow bursts near a boundary. A sliding-window implementation is fairer at higher Redis cost.
- Tables are auto-created for a frictionless demo. Production deployments should apply versioned database migrations before application startup.
