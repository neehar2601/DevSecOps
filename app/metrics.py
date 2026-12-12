"""Metrics, exposed two ways from one set of call sites:

* Prometheus: scrape GET /metrics
* CloudWatch: Embedded Metric Format (EMF) JSON lines on stdout. Any CloudWatch
  Logs pipeline (awslogs driver, Fluent Bit, CloudWatch agent) turns these into
  real metrics with no SDK and no extra IAM permissions in the app.

Selected with METRICS_BACKEND=prometheus|cloudwatch|both|none.
"""

import json
import sys
import time

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

from app.config import get_settings

HTTP_REQUESTS = Counter("http_requests_total", "Total HTTP requests", ["method", "path", "status"])
HTTP_LATENCY = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "path"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5),
)
HTTP_IN_PROGRESS = Gauge("http_requests_in_progress", "Requests currently in flight")
LOGIN_ATTEMPTS = Counter("auth_login_attempts_total", "Login attempts by result", ["result"])
ITEM_OPS = Counter("items_operations_total", "Item operations", ["operation"])
APP_INFO = Gauge("app_info", "Build info", ["version", "environment"])


def prometheus_on() -> bool:
    return get_settings().metrics_backend in ("prometheus", "both")


def cloudwatch_on() -> bool:
    return get_settings().metrics_backend in ("cloudwatch", "both")


def init_app_info() -> None:
    s = get_settings()
    APP_INFO.labels(version=s.version, environment=s.environment).set(1)


def render_prometheus() -> tuple[bytes, str]:
    return generate_latest(), CONTENT_TYPE_LATEST


def _emit_emf(
    metrics: list[tuple[str, float, str]],
    dimension_sets: list[list[str]],
    dims: dict[str, str],
) -> None:
    s = get_settings()
    record = {
        "_aws": {
            "Timestamp": int(time.time() * 1000),
            "CloudWatchMetrics": [
                {
                    "Namespace": s.cloudwatch_namespace,
                    "Dimensions": dimension_sets,
                    "Metrics": [{"Name": n, "Unit": u} for n, _, u in metrics],
                }
            ],
        },
        **dims,
        **{n: v for n, v, _ in metrics},
    }
    sys.stdout.write(json.dumps(record) + "\n")
    sys.stdout.flush()


def record_request(method: str, path: str, status_code: int, seconds: float) -> None:
    if prometheus_on():
        HTTP_REQUESTS.labels(method, path, str(status_code)).inc()
        HTTP_LATENCY.labels(method, path).observe(seconds)
    if cloudwatch_on():
        _emit_emf(
            [("RequestCount", 1, "Count"), ("Latency", seconds * 1000, "Milliseconds")],
            [["Service"], ["Service", "StatusClass"], ["Service", "Method", "Path"]],
            {
                "Service": get_settings().service_name,
                "StatusClass": f"{status_code // 100}xx",
                "Method": method,
                "Path": path,
            },
        )


def record_login(result: str) -> None:
    """result: success | bad_credentials"""
    if prometheus_on():
        LOGIN_ATTEMPTS.labels(result).inc()
    if cloudwatch_on():
        _emit_emf(
            [("LoginAttempts", 1, "Count")],
            [["Service", "Result"]],
            {"Service": get_settings().service_name, "Result": result},
        )


def record_item_op(operation: str) -> None:
    if prometheus_on():
        ITEM_OPS.labels(operation).inc()
    if cloudwatch_on():
        _emit_emf(
            [("ItemOperations", 1, "Count")],
            [["Service", "Operation"]],
            {"Service": get_settings().service_name, "Operation": operation},
        )
