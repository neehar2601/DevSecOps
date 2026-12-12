import json


def test_prometheus_endpoint_exposes_http_and_business_metrics(client, auth_headers):
    client.post("/items", json={"title": "t"}, headers=auth_headers)
    client.get("/items/9999", headers=auth_headers)  # 404
    body = client.get("/metrics").text
    assert "http_requests_total" in body
    assert 'path="/items/{item_id}"' in body  # templated path, low cardinality
    assert 'status="404"' in body
    assert "http_request_duration_seconds_bucket" in body
    assert 'auth_login_attempts_total{result="success"}' in body
    assert 'items_operations_total{operation="create"}' in body
    assert "app_info" in body


def test_unmatched_paths_do_not_explode_cardinality(client):
    client.get("/random/path/1")
    client.get("/random/path/2")
    body = client.get("/metrics").text
    assert 'path="unmatched"' in body
    assert "/random/path" not in body


def test_failed_login_metric(client):
    client.post("/auth/login", json={"username": "nobody", "password": "whatever-123"})
    assert 'result="bad_credentials"' in client.get("/metrics").text


def test_cloudwatch_emf_lines_emitted(client, capsys):
    client.get("/health")
    emf = [json.loads(line) for line in capsys.readouterr().out.splitlines() if "_aws" in line]
    rec = next(r for r in emf if r.get("Path") == "/health")
    directive = rec["_aws"]["CloudWatchMetrics"][0]
    assert directive["Namespace"] == "DevSecOpsDemo"
    assert {m["Name"] for m in directive["Metrics"]} == {"RequestCount", "Latency"}
    assert ["Service", "StatusClass"] in directive["Dimensions"]
    assert rec["StatusClass"] == "2xx" and rec["RequestCount"] == 1
    # every declared dimension must exist as a root key
    for dim_set in directive["Dimensions"]:
        assert all(d in rec for d in dim_set)


def test_metrics_endpoint_not_self_recorded(client):
    client.get("/metrics")
    assert 'path="/metrics"' not in client.get("/metrics").text
