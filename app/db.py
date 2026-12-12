from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import get_settings


class Base(DeclarativeBase):
    pass


_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def get_engine() -> Engine:
    global _engine, _session_factory
    if _engine is None:
        url = get_settings().sqlalchemy_url
        kwargs: dict = {"pool_pre_ping": True}
        if isinstance(url, str) and url.startswith("sqlite"):
            kwargs["connect_args"] = {"check_same_thread": False}
            if url in ("sqlite://", "sqlite:///:memory:"):
                kwargs["poolclass"] = StaticPool
        _engine = create_engine(url, **kwargs)
        _session_factory = sessionmaker(bind=_engine, autoflush=False)
    return _engine


def get_db() -> Iterator[Session]:
    get_engine()
    if _session_factory is None:  # pragma: no cover
        raise RuntimeError("database not initialised")
    db = _session_factory()
    try:
        yield db
    finally:
        db.close()
