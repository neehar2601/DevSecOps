import os

# Must be set before the app is imported.
os.environ["JWT_SECRET"] = "test-secret-not-for-production-use-0123456789"
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["METRICS_BACKEND"] = "both"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, get_engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db():
    engine = get_engine()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def make_user(client, name="alice", password="correct-horse-battery"):
    client.post("/auth/register", json={"username": name, "password": password})
    r = client.post("/auth/login", json={"username": name, "password": password})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def auth_headers(client):
    return make_user(client)
