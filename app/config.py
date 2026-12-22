from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL


class Settings(BaseSettings):
    """All configuration comes from the environment. There is deliberately no
    default for jwt_secret, so the app refuses to start without one."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    jwt_secret: str
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 30
    database_url: str = "sqlite:///./app.db"

    # Preferred for Postgres: separate parts, so passwords with @ : / # etc.
    # never have to be URL-encoded. When DB_HOST is set it overrides DATABASE_URL.
    db_host: str | None = None
    db_port: int = 5432
    db_user: str = "app"
    db_password: str | None = None
    db_name: str = "app"

    service_name: str = "secure-api"
    environment: str = "dev"
    version: str = "0.1.0"
    log_level: str = "INFO"

    # prometheus | cloudwatch | both | none
    metrics_backend: str = "prometheus"
    cloudwatch_namespace: str = "DevSecOpsDemo"

    @property
    def docs_enabled(self) -> bool:
        """Interactive API docs (Swagger UI) only in dev and local environments."""
        return self.environment.lower() in {"dev", "local"}

    @property
    def sqlalchemy_url(self) -> str | URL:
        if self.db_host:
            return URL.create(
                "postgresql+psycopg2",
                username=self.db_user,
                password=self.db_password,
                host=self.db_host,
                port=self.db_port,
                database=self.db_name,
            )
        return self.database_url


@lru_cache
def get_settings() -> Settings:
    return Settings()
