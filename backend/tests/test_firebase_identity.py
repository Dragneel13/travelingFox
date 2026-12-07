from contextlib import contextmanager

import pytest
from fastapi import HTTPException

from app import firebase_identity, main
from app.schemas import FirebaseProfileRequest
from test_phase1_auth import FakeConnection, Result


def test_admin_verifies_firebase_signature_and_revocation(monkeypatch):
    seen = {}
    monkeypatch.setattr(firebase_identity, "_get_app", lambda: "firebase-app")

    def verify(token, app, check_revoked, clock_skew_seconds=0):
        seen.update(token=token, app=app, check_revoked=check_revoked, clock_skew_seconds=clock_skew_seconds)
        return {"uid": "firebase-uid", "email": "user@example.test", "email_verified": True}

    monkeypatch.setattr(firebase_identity.firebase_auth, "verify_id_token", verify)
    identity = firebase_identity.verify_firebase_id_token("opaque-id-token")

    assert identity["uid"] == "firebase-uid"
    assert seen == {"token": "opaque-id-token", "app": "firebase-app", "check_revoked": True, "clock_skew_seconds": 60}


def test_invalid_firebase_token_is_rejected(monkeypatch):
    monkeypatch.setattr(firebase_identity, "_get_app", lambda: "firebase-app")
    monkeypatch.setattr(firebase_identity.firebase_auth, "verify_id_token", lambda *args, **kwargs: (_ for _ in ()).throw(ValueError("bad token")))
    with pytest.raises(firebase_identity.FirebaseTokenInvalid):
        firebase_identity.verify_firebase_id_token("invalid")


def test_firebase_certificate_fetch_failure_is_retryable_not_invalid_credentials(monkeypatch):
    monkeypatch.setattr(firebase_identity, "_get_app", lambda: "firebase-app")
    error_type = firebase_identity.firebase_auth.CertificateFetchError
    monkeypatch.setattr(firebase_identity.firebase_auth, "verify_id_token", lambda *args, **kwargs: (_ for _ in ()).throw(error_type("temporary fetch failure", None)))
    with pytest.raises(firebase_identity.FirebaseVerificationUnavailable):
        firebase_identity.verify_firebase_id_token("opaque-id-token")


def test_identity_requires_email():
    with pytest.raises(HTTPException) as error:
        firebase_identity.get_verified_firebase_identity({"uid": "uid", "email": None})
    assert error.value.status_code == 401


def test_current_user_maps_by_uid_and_ignores_legacy_database_verification_flag(monkeypatch):
    row = {"id": 8, "display_name": "Nia", "email": "nia@example.test", "profile_image_url": None,
           "onboarding_complete": True, "is_demo": False, "email_verified": False, "created_at": None}
    fake = FakeConnection(lambda sql, params: Result(row=row))

    @contextmanager
    def open_connection():
        yield fake

    monkeypatch.setattr(firebase_identity, "connection", open_connection)
    user = firebase_identity.get_current_user({"uid": "verified-uid", "email_verified": True, "email": "nia@example.test"})

    query, params = fake.statements[0]
    assert "WHERE firebase_uid=%s" in query
    assert params == ("verified-uid",)
    assert "email_verified=TRUE" not in query
    assert user["email_verified"] is True  # sourced from verified Firebase claims


def test_verified_firebase_identity_links_existing_postgres_profile_without_duplicate(monkeypatch):
    existing = {"id": 41, "display_name": "Nia Existing", "email": "nia@example.test",
                "profile_image_url": None, "onboarding_complete": True, "is_demo": False,
                "created_at": None, "firebase_uid": None}
    mapped = {**existing, "firebase_uid": "firebase-uid", "email_verified": False}

    def execute(sql, params):
        if "WHERE firebase_uid=%s FOR UPDATE" in sql:
            return Result()
        if "WHERE LOWER(email)=LOWER(%s) FOR UPDATE" in sql:
            return Result(row=existing)
        if "WHERE firebase_uid=%s" in sql:
            return Result(row=mapped)
        return Result()

    fake = FakeConnection(execute)

    @contextmanager
    def open_connection():
        yield fake

    monkeypatch.setattr(main, "connection", open_connection)
    identity = {"uid": "firebase-uid", "email": "Nia@Example.test", "email_verified": True}
    user = main.sync_firebase_profile(FirebaseProfileRequest(display_name="Different Name"), identity)

    statements = [sql for sql, _ in fake.statements]
    assert any("SET firebase_uid=%s,email=%s,email_verified=TRUE" in sql for sql in statements)
    assert not any("INSERT INTO public.users" in sql for sql in statements)
    assert user["id"] == 41
    assert user["display_name"] == "Nia Existing"  # existing profile data is preserved
    assert user["email_verified"] is True  # trusted token claim overrides stale DB flag


def test_new_verified_firebase_user_gets_one_postgres_profile(monkeypatch):
    created = {"id": 52, "display_name": "New User", "email": "new@example.test",
               "profile_image_url": None, "onboarding_complete": False, "is_demo": False,
               "created_at": None, "firebase_uid": "new-uid"}

    def execute(sql, params):
        if "WHERE firebase_uid=%s FOR UPDATE" in sql or "WHERE LOWER(email)=LOWER(%s) FOR UPDATE" in sql:
            return Result()
        if "INSERT INTO public.users" in sql:
            assert params == ("New User", "new@example.test", "new-uid")
            return Result(row=created)
        if "WHERE firebase_uid=%s" in sql:
            return Result(row=created)
        return Result()

    fake = FakeConnection(execute)

    @contextmanager
    def open_connection():
        yield fake

    monkeypatch.setattr(main, "connection", open_connection)
    identity = {"uid": "new-uid", "email": "new@example.test", "email_verified": True}
    result = main.sync_firebase_profile(FirebaseProfileRequest(display_name="New User"), identity)
    assert result["id"] == 52
    assert sum("INSERT INTO public.users" in sql for sql, _ in fake.statements) == 1


def test_firebase_migration_only_adds_nullable_mapping_and_unique_index():
    from importlib.util import module_from_spec, spec_from_file_location
    from pathlib import Path

    path = Path(__file__).parents[1] / "migrations" / "004_firebase_identity.py"
    spec = spec_from_file_location("firebase_migration", path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    fake = FakeConnection(lambda sql, params: Result())

    module.apply(fake)

    sql = " ".join(statement for statement, _ in fake.statements)
    assert "ADD COLUMN IF NOT EXISTS firebase_uid TEXT" in sql
    assert "CREATE UNIQUE INDEX" in sql
    assert not any(word in sql.upper() for word in ("UPDATE ", "DELETE ", "DROP ", "TRUNCATE "))


def test_api_has_no_parallel_legacy_password_or_email_token_auth_routes():
    paths = {route.path for route in main.app.routes}
    assert "/api/auth/profile" in paths
    assert "/api/auth/me" in paths
    assert not paths.intersection({
        "/api/auth/register", "/api/auth/login", "/api/auth/logout",
        "/api/auth/verify-email", "/api/auth/resend-verification",
    })

