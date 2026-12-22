import logging
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import metrics
from app.config import get_settings
from app.db import Base, get_db, get_engine
from app.logging_config import request_id_ctx, setup_logging
from app.routes import auth, items

log = logging.getLogger("app")

STATIC_DIR = Path(__file__).parent / "static"

BASE_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}

# API responses: nothing may load or run.
API_CSP = "default-src 'none'; frame-ancestors 'none'"
# The UI: only same-origin scripts and styles, no inline code, no third parties.
UI_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)
# Swagger UI (dev and local only) needs a CDN and an inline initialiser, so it gets its own,
# looser policy. It is switched off entirely in other environments.
DOCS_CSP = (
    "default-src 'none'; script-src 'self' https://cdn.jsdelivr.net 'unsafe-inline'; "
    "style-src 'self' https://cdn.jsdelivr.net; "
    "img-src 'self' data: https://fastapi.tiangolo.com; connect-src 'self'; "
    "frame-ancestors 'none'"
)


# Plain (non-APIRoute) paths FastAPI registers itself; a fixed set, so labels stay low-cardinality.
FRAMEWORK_PATHS = {"/openapi.json", "/docs", "/docs/oauth2-redirect"}


def headers_for(path: str) -> dict[str, str]:
    """Security headers per route family: UI, interactive docs, or plain API."""
    if path == "/" or path.startswith("/static/"):
        return {**BASE_HEADERS, "Content-Security-Policy": UI_CSP, "Cache-Control": "no-cache"}
    if path.startswith("/docs"):
        return {**BASE_HEADERS, "Content-Security-Policy": DOCS_CSP, "Cache-Control": "no-store"}
    return {**BASE_HEADERS, "Content-Security-Policy": API_CSP, "Cache-Control": "no-store"}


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
    settings = get_settings()
    app = FastAPI(
        title="Secure API",
        lifespan=lifespan,
        docs_url="/docs" if settings.docs_enabled else None,
        redoc_url=None,
    )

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
            if route:
                path = route.path  # template, not raw URL
            elif request.url.path.startswith("/static/"):
                path = "/static"
            elif request.url.path in FRAMEWORK_PATHS:
                path = request.url.path
            else:
                path = "unmatched"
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
                for k, v in headers_for(request.url.path).items():
                    response.headers[k] = v

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html", media_type="text/html")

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
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app


app = create_app()
