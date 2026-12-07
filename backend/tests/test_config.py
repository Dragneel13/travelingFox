import hashlib
from urllib.parse import urlsplit

from app import config, db, main
from app.config import Settings


def test_dotenv_path_is_absolute_and_anchored_to_backend():
    assert config.ENV_FILE.is_absolute()
    assert config.ENV_FILE == config.BACKEND_ROOT / ".env"


def test_pg_variables_from_env_file_build_password_bearing_url(tmp_path):
    env_file = tmp_path / "backend.env"
    env_file.write_text(
        "PGHOST=127.0.0.1\nPGPORT=5433\nPGDATABASE=travelingFox\nPGUSER=postgres\nPGPASSWORD=example-secret\n",
        encoding="utf-8",
    )
    settings = Settings(_env_file=env_file)
    parsed = urlsplit(settings.database_url)
    assert parsed.hostname == "127.0.0.1"
    assert parsed.port == 5433
    assert parsed.path == "/travelingFox"
    assert bool(parsed.password)
    assert settings.database_password_present is True
    assert "example-secret" not in repr(settings)


def test_process_database_url_overrides_dotenv_and_uses_pgpassword_if_needed(tmp_path, monkeypatch):
    env_file = tmp_path / "backend.env"
    env_file.write_text("DATABASE_URL=postgresql://dotenv-user@dotenv-host:5433/dotenv-db\n", encoding="utf-8")
    monkeypatch.setenv("DATABASE_URL", "postgresql://postgres@127.0.0.1:5433/travelingFox")
    monkeypatch.setenv("PGPASSWORD", "environment-secret")
    settings = Settings(_env_file=env_file)
    parsed = urlsplit(settings.database_url)
    assert parsed.hostname == "127.0.0.1"
    assert parsed.path == "/travelingFox"
    assert bool(parsed.password)
    assert "environment-secret" not in repr(settings)


def test_safe_config_health_reports_only_password_presence():
    result = main.database_config_health()
    assert isinstance(result["database_password_configured"], bool)
    assert isinstance(result["database_url_source"], str)
    assert set(result) == {"database_password_configured", "database_url_source"}
    assert "password" not in repr(result).lower().replace("database_password_configured", "")
    assert "database_url" not in result


def test_database_connection_passes_resolved_url_to_psycopg(monkeypatch):
    class FakeConn:
        def close(self):
            pass

    captured = []
    monkeypatch.setattr(db.psycopg, "connect", lambda url, **kwargs: (captured.append(url) or FakeConn()))
    with db.connection():
        pass
    assert len(captured) == 1
    assert hashlib.sha256(captured[0].encode()).digest() == hashlib.sha256(db.settings.database_url.encode()).digest()
