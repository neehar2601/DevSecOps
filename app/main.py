import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import metrics
from app.config import get_settings
from app.db import Base, get_db, get_engine
from app.logging_config import request_id_ctx, setup_logging
from app.routes import auth, items

log = logging.getLogger("app")

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
}


@asynccontextmanager
async def lifespan(_: FastAPI):
    s = get_settings()
    setup_logging(s.log_level)
    # Fine for a demo. Use Alembic migrations in a real deployment.
    Base.metadata.create_all(get_engine())
    metrics.init_app_info()
    log.info("startup", extra={"extra_fields": {"backend": s.metrics_backend}})
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="Secure API", lifespan=lifespan)

    @app.middleware("http")
    async def observe(request: Request, call_next):
        rid = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        request_id_ctx.set(rid)
        start = time.perf_counter()
        metrics.HTTP_IN_PROGRESS.inc()
        status_code = 500
        response = None
        try:
            response = await call_next(request)
            status_code = response.status_code
            return response
        finally:
            metrics.HTTP_IN_PROGRESS.dec()
            elapsed = time.perf_counter() - start
            route = request.scope.get("route")
            path = route.path if route else "unmatched"  # template, not raw URL
            if path != "/metrics":
                metrics.record_request(request.method, path, status_code, elapsed)
                log.info(
                    "request",
                    extra={
                        "extra_fields": {
                            "method": request.method,
                            "path": path,
                            "status": status_code,
                            "duration_ms": round(elapsed * 1000, 2),
                        }
                    },
                )
            if response is not None:
                response.headers["X-Request-ID"] = rid
                for k, v in SECURITY_HEADERS.items():
                    response.headers[k] = v

    @app.get("/health", tags=["ops"])
    def health() -> dict:
        return {"status": "ok"}

    @app.get("/ready", tags=["ops"])
    def ready(db: Session = Depends(get_db)) -> Response:
        try:
            db.execute(text("SELECT 1"))
        except Exception:
            return Response('{"status":"unavailable"}', 503, media_type="application/json")
        return Response('{"status":"ready"}', 200, media_type="application/json")

    if metrics.prometheus_on():

        @app.get("/metrics", include_in_schema=False)
        def prometheus_metrics() -> Response:
            body, content_type = metrics.render_prometheus()
            return Response(body, media_type=content_type)

    app.include_router(auth.router)
    app.include_router(items.router)
    return app


app = create_app()
