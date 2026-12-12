from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi import HTTPException

from app.auth import decode_access_token, hash_password, verify_password
from app.config import get_settings

CREDS = {"username": "alice", "password": "correct-horse-battery"}


def test_register_and_login(client):
    assert client.post("/auth/register", json=CREDS).status_code == 201
    r = client.post("/auth/login", json=CREDS)
    assert r.status_code == 200 and r.json()["token_type"] == "bearer"


def test_duplicate_registration(client):
    client.post("/auth/register", json=CREDS)
    assert client.post("/auth/register", json=CREDS).status_code == 409


def test_wrong_password_and_unknown_user_same_response(client):
    client.post("/auth/register", json=CREDS)
    bad_pw = client.post("/auth/login", json={**CREDS, "password": "wrong-password-1"})
    no_user = client.post("/auth/login", json={"username": "ghost", "password": "whatever-123"})
    assert bad_pw.status_code == no_user.status_code == 401
    assert bad_pw.json() == no_user.json()


@pytest.mark.parametrize(
    "payload",
    [
        {"username": "ab", "password": "long-enough-pw"},
        {"username": "bad name!", "password": "long-enough-pw"},
        {"username": "alice", "password": "short"},
        {"username": "alice", "password": "é" * 40},  # 80 bytes > bcrypt limit
    ],
)
def test_input_validation(client, payload):
    assert client.post("/auth/register", json=payload).status_code == 422


def test_password_hashing():
    h = hash_password("hunter2hunter2")
    assert h != "hunter2hunter2" and verify_password("hunter2hunter2", h)
    assert not verify_password("nope", h)
    assert not verify_password("x", "not-a-valid-hash")


def _token(claims, secret=None, alg="HS256"):
    s = get_settings()
    return jwt.encode(claims, secret or s.jwt_secret, algorithm=alg)


def test_jwt_expired_rejected():
    now = datetime.now(UTC)
    t = _token({"sub": "alice", "exp": now - timedelta(minutes=1)})
    with pytest.raises(HTTPException) as e:
        decode_access_token(t)
    assert e.value.status_code == 401


def test_jwt_wrong_signature_rejected():
    t = _token({"sub": "alice", "exp": datetime.now(UTC) + timedelta(minutes=5)}, secret="x" * 40)
    with pytest.raises(HTTPException):
        decode_access_token(t)


def test_jwt_alg_none_rejected():
    claims = {"sub": "alice", "exp": datetime.now(UTC) + timedelta(minutes=5)}
    t = jwt.encode(claims, key=None, algorithm="none")
    with pytest.raises(HTTPException):
        decode_access_token(t)


def test_jwt_other_algorithm_rejected():
    claims = {"sub": "alice", "exp": datetime.now(UTC) + timedelta(minutes=5)}
    t = _token(claims, alg="HS512")
    with pytest.raises(HTTPException):
        decode_access_token(t)


def test_jwt_missing_claims_rejected():
    with pytest.raises(HTTPException):
        decode_access_token(_token({"sub": "alice"}))  # no exp
    with pytest.raises(HTTPException):
        decode_access_token(_token({"exp": datetime.now(UTC) + timedelta(minutes=5)}))


def test_protected_route_requires_valid_bearer(client):
    assert client.get("/items").status_code == 401
    assert client.get("/items", headers={"Authorization": "Basic abc"}).status_code == 401
    assert client.get("/items", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_token_for_deleted_user_rejected(client):
    t = _token({"sub": "ghost", "exp": datetime.now(UTC) + timedelta(minutes=5)})
    assert client.get("/items", headers={"Authorization": f"Bearer {t}"}).status_code == 401
