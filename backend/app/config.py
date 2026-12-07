import os
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


BACKEND_ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = BACKEND_ROOT / ".env"


class Settings(BaseSettings):
    # Environment variables override backend/.env; the file path is absolute so
    # launching uvicorn or migrate.py from another directory is deterministic.
    database_url: str = Field(default="", repr=False)
    pg_host: str = Field(default="127.0.0.1", validation_alias="PGHOST", repr=False)
    pg_port: int = Field(default=5433, validation_alias="PGPORT", repr=False)
    pg_database: str = Field(default="travelingFox", validation_alias="PGDATABASE", repr=False)
    pg_user: str = Field(default="postgres", validation_alias="PGUSER", repr=False)
    pg_password: SecretStr = Field(default=SecretStr(""), validation_alias="PGPASSWORD")
    frontend_origin: str = "http://localhost:5173"
    firebase_project_id: str = ""
    firebase_service_account_file: str = Field(default="", repr=False)
    session_cookie_secure: bool = False
    osrm_base_url: str = "https://router.project-osrm.org"
    osrm_profile: str = "driving"
    poi_radius_meters: int = 1000
    places_limit: int = 5000
    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore")

    @model_validator(mode="after")
    def build_database_url(self):
        if not self.database_url.strip():
            auth = quote(self.pg_user, safe="")
            password = self.pg_password.get_secret_value()
            if password:
                auth += ":" + quote(password, safe="")
            self.database_url = f"postgresql://{auth}@{self.pg_host}:{self.pg_port}/{quote(self.pg_database, safe='')}"
            return self

        # When DATABASE_URL supplies the endpoint but omits its password,
        # honor an explicit PGPASSWORD setting instead of silently dropping it.
        password = self.pg_password.get_secret_value()
        parts = urlsplit(self.database_url)
        if password and parts.hostname and not parts.password:
            username = parts.username or self.pg_user
            host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
            port = f":{parts.port}" if parts.port else ""
            authority = quote(username, safe="%") + ":" + quote(password, safe="") + "@" + host + port
            self.database_url = urlunsplit((parts.scheme, authority, parts.path, parts.query, parts.fragment))
        return self

    @property
    def database_password_present(self) -> bool:
        try:
            url_password = urlsplit(self.database_url).password
        except ValueError:
            url_password = None
        return bool(url_password or self.pg_password.get_secret_value())

    @property
    def database_url_source(self) -> str:
        if os.getenv("DATABASE_URL", "").strip():
            return "process environment: DATABASE_URL"
        if ENV_FILE.exists():
            from dotenv import dotenv_values
            keys = dotenv_values(ENV_FILE, encoding="utf-8")
            if str(keys.get("DATABASE_URL") or "").strip():
                return "backend/.env: DATABASE_URL"
            if any(str(keys.get(key) or "").strip() for key in ("PGHOST", "PGPORT", "PGDATABASE", "PGUSER", "PGPASSWORD")):
                return "backend/.env: PG* settings"
        if any(os.getenv(key) for key in ("PGHOST", "PGPORT", "PGDATABASE", "PGUSER", "PGPASSWORD")):
            return "process environment: PG* settings"
        return "built-in defaults"


settings = Settings()

