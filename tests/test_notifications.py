import uuid


def notification_payload(**overrides):
    payload = {
        "user_id": "user-123",
        "channels": ["email", "sms"],
        "priority": "high",
        "subject": "Order update",
        "body": "Your order has shipped",
    }
    payload.update(overrides)
    return payload


def test_create_and_get_notification(client):
    response = client.post(
        "/api/v1/notifications",
        json=notification_payload(),
        headers={"Idempotency-Key": "request-1"},
    )
    assert response.status_code == 202
    data = response.json()
    assert data["status"] == "pending"
    assert {item["channel"] for item in data["deliveries"]} == {"email", "sms"}

    fetched = client.get(f"/api/v1/notifications/{data['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["id"] == data["id"]


def test_get_user_notification_history_is_paginated_and_user_scoped(client):
    for index in range(3):
        response = client.post(
            "/api/v1/notifications",
            json=notification_payload(body=f"Message {index}"),
            headers={"Idempotency-Key": f"history-{index}"},
        )
        assert response.status_code == 202

    other = client.post(
        "/api/v1/notifications",
        json=notification_payload(user_id="another-user"),
        headers={"Idempotency-Key": "other-user-history"},
    )
    assert other.status_code == 202

    history = client.get("/api/v1/users/user-123/notifications?limit=2&offset=1")
    assert history.status_code == 200
    assert len(history.json()) == 2
    assert {item["user_id"] for item in history.json()} == {"user-123"}


def test_idempotent_replay_returns_original_notification(client):
    headers = {"Idempotency-Key": "same-key"}
    first = client.post("/api/v1/notifications", json=notification_payload(), headers=headers)
    second = client.post("/api/v1/notifications", json=notification_payload(), headers=headers)

    assert first.status_code == 202
    assert second.status_code == 200
    assert first.json()["id"] == second.json()["id"]


def test_idempotency_key_cannot_be_reused_for_different_request(client):
    headers = {"Idempotency-Key": "reused-key"}
    client.post("/api/v1/notifications", json=notification_payload(), headers=headers)
    response = client.post(
        "/api/v1/notifications",
        json=notification_payload(body="Different content"),
        headers=headers,
    )
    assert response.status_code == 409


def test_user_preferences_filter_disabled_channels(client):
    preferences = client.post(
        "/api/v1/users/user-123/preferences",
        json={"channels": {"sms": False}},
    )
    assert preferences.status_code == 200
    assert preferences.json()["channels"]["sms"] is False

    response = client.post(
        "/api/v1/notifications",
        json=notification_payload(),
        headers={"Idempotency-Key": "preferences-key"},
    )
    assert response.status_code == 202
    assert [item["channel"] for item in response.json()["deliveries"]] == ["email"]


def test_rejects_when_all_requested_channels_are_disabled(client):
    client.post(
        "/api/v1/users/user-123/preferences",
        json={"channels": {"email": False}},
    )
    response = client.post(
        "/api/v1/notifications",
        json=notification_payload(channels=["email"]),
        headers={"Idempotency-Key": "disabled-key"},
    )
    assert response.status_code == 422


def test_template_substitution(client):
    template = client.post(
        "/api/v1/templates",
        json={
            "name": f"order-shipped-{uuid.uuid4()}",
            "subject": "Order {{ order_id }}",
            "body": "Hello {{ name }}, your order has shipped.",
        },
    )
    response = client.post(
        "/api/v1/notifications",
        json=notification_payload(
            body=None,
            subject=None,
            template_id=template.json()["id"],
            variables={"name": "Asha", "order_id": "42"},
        ),
        headers={"Idempotency-Key": "template-key"},
    )
    assert response.status_code == 202
    assert response.json()["subject"] == "Order 42"
    assert response.json()["body"] == "Hello Asha, your order has shipped."


def test_missing_idempotency_key_is_rejected(client):
    response = client.post("/api/v1/notifications", json=notification_payload())
    assert response.status_code == 422
