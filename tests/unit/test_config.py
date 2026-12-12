import pytest
from pydantic import ValidationError

from app.config import Settings


def test_jwt_secret_is_required(monkeypatch):
    monkeypatch.delenv("JWT_SECRET", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_db_password_with_special_characters_is_not_parsed_as_host():
    s = Settings(
        _env_file=None,
        jwt_secret="x",
        db_host="db",
        db_password="p@ss:/word#2501",
    )
    url = s.sqlalchemy_url
    assert url.host == "db"
    assert url.password == "p@ss:/word#2501"
    assert url.drivername == "postgresql+psycopg2"


def test_database_url_used_when_no_db_host():
    s = Settings(_env_file=None, jwt_secret="x", database_url="sqlite://")
    assert s.sqlalchemy_url == "sqlite://"
