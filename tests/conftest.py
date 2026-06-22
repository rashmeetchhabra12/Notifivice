import os

os.environ["NOTIFICATION_DATABASE_URL"] = "sqlite+pysqlite:///./notification-test.db"
os.environ["NOTIFICATION_REDIS_URL"] = "redis://unused:6379/0"

import fakeredis
import pytest
from fastapi.testclient import TestClient

from app.database import Base, engine
from app.main import app
from app.rate_limit import rate_limiter


@pytest.fixture(autouse=True)
def clean_database():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    rate_limiter.client = fakeredis.FakeRedis(decode_responses=True)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr("app.api.publish_outbox.delay", lambda: None)
    with TestClient(app) as test_client:
        yield test_client
