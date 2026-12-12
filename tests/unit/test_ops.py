def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_ready_checks_db(client):
    assert client.get("/ready").status_code == 200


def test_security_headers_and_request_id(client):
    r = client.get("/health", headers={"X-Request-ID": "abc123"})
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"
    assert r.headers["X-Request-ID"] == "abc123"


def test_request_id_generated(client):
    assert len(client.get("/health").headers["X-Request-ID"]) == 32
