from app.rate_limit import rate_limiter


def test_per_user_rate_limit(client):
    rate_limiter.limit = 1
    payload = {"user_id": "limited", "channels": ["push"], "body": "Hello"}
    first = client.post("/api/v1/notifications", json=payload, headers={"Idempotency-Key": "one"})
    second = client.post("/api/v1/notifications", json=payload, headers={"Idempotency-Key": "two"})
    assert first.status_code == 202
    assert second.status_code == 429
    rate_limiter.limit = 100
