# Notification Service

A reliable asynchronous backend for sending email, SMS, and push notifications. It supports user preferences, priority delivery, strict templates, delivery tracking, idempotency, per-user rate limiting, persistent queueing, and exponential-backoff retries.

## Tech stack

- **FastAPI** - typed REST APIs, validation, and generated OpenAPI documentation.
- **PostgreSQL + SQLAlchemy** - transactional storage for notification and delivery state.
- **Redis + Celery** - asynchronous delivery, priority handling, retries, and rate limiting.
- **Transactional outbox** - stores queue intent in the same transaction as the notification, avoiding the database/broker dual-write gap.
- **Pytest** - API and business-logic tests.
- **Docker Compose** - local API, worker, scheduler, PostgreSQL, and Redis setup.

## Run locally

The simplest path requires Docker Desktop:

```bash
docker compose up --build
```

The API is available at `http://localhost:8000`, Swagger UI at `http://localhost:8000/docs`, and the OpenAPI document at `http://localhost:8000/openapi.json`.

To stop the stack:

```bash
docker compose down
```

To remove local database and Redis volumes as well:

```bash
docker compose down --volumes
```

### Run without Docker

PostgreSQL and Redis must already be running locally. Create a PostgreSQL database and user matching the connection string below, then create a `.env` file:

```env
NOTIFICATION_DATABASE_URL=postgresql+psycopg://notification:notification@localhost:5432/notification
NOTIFICATION_REDIS_URL=redis://localhost:6379/0
```

Install the project and start these processes in separate terminals:

```bash
pip install -e ".[dev]"
uvicorn app.main:app --reload
celery -A app.celery_app.celery_app worker --loglevel=info
celery -A app.celery_app.celery_app beat --loglevel=info
```

On Windows, start the worker with `--pool=solo`.

The application creates its tables on startup for this demo project.

## Run tests and linting

With Python 3.11+ installed:

```bash
python -m venv .venv
source .venv/bin/activate  # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest --cov=app
ruff check .
```

Tests use SQLite and an in-process fake Redis instance; PostgreSQL and Redis do not need to be running.

## API overview

All business endpoints use the `/api/v1` prefix.

### Send a notification

```http
POST /api/v1/notifications
Idempotency-Key: checkout-1234
Content-Type: application/json

{
  "user_id": "user-123",
  "channels": ["email", "sms"],
  "priority": "high",
  "subject": "Order update",
  "body": "Your order has shipped",
  "variables": {}
}
```

Returns `202 Accepted` for a newly queued notification. Replaying the same key and payload returns the original notification with `200 OK`; reusing the key for a different payload returns `409 Conflict`.

### Retrieve delivery status

```http
GET /api/v1/notifications/{notification_id}
```

### Retrieve a user's notification history

```http
GET /api/v1/users/{user_id}/notifications?limit=20&offset=0
```

Results are returned newest first. `limit` is capped at 100.

### Set or retrieve preferences

```http
POST /api/v1/users/{user_id}/preferences
GET  /api/v1/users/{user_id}/preferences
```

```json
{"channels": {"email": true, "sms": false, "push": true}}
```

Unspecified preferences default to enabled.

### Templates

```http
POST /api/v1/templates
GET  /api/v1/templates
```

Templates use Jinja-style variables such as `Hello {{ name }}`. Missing variables fail validation instead of silently producing broken messages.

## Assumptions

- Authentication and authorization are handled by an upstream API gateway.
- `user_id` refers to a user managed by another service; this service stores only the identifier.
- Contact details are resolved by real channel providers from `user_id`; the included mock providers do not require them.
- Mock providers immediately confirm delivery unless their configurable failure simulation is enabled.
- Delivery is **at least once**. Database state and idempotent processing prevent duplicate internal work, but a real provider integration should also pass an idempotency key where supported.
- A channel without a stored preference is opted in. A request is rejected if every requested channel is opted out.
- A notification is `failed` if any channel permanently fails; per-channel records preserve the detailed partial result.
- Rate limiting fails closed when Redis is unavailable, because accepting unmetered traffic could overload providers.

See [DESIGN.md](DESIGN.md) for architecture, schema, failure handling, scaling, and trade-offs.
