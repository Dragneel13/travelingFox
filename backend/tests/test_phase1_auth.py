from contextlib import contextmanager, nullcontext

import pytest
from fastapi import HTTPException

from app import firebase_identity, main
from app.schemas import PreferencesRequest


class Result:
    def __init__(self, row=None, rows=None):
        self.row = row
        self.rows = rows or []

    def fetchone(self):
        return self.row

    def fetchall(self):
        return self.rows


class FakeConnection:
    def __init__(self, execute):
        self._execute = execute
        self.statements = []

    def execute(self, sql, params=None):
        self.statements.append((" ".join(sql.split()), params))
        return self._execute(sql, params)

    def transaction(self):
        return nullcontext()

    def commit(self):
        pass


class TransactionTrackingConnection(FakeConnection):
    transaction_statement_count = None

    def transaction(self):
        self.transaction_statement_count = len(self.statements)
        return nullcontext()


def bind_connection(monkeypatch, fake, target=main):
    @contextmanager
    def open_connection():
        yield fake
    monkeypatch.setattr(target, "connection", open_connection)


def test_firebase_identity_guard_requires_email():
    with pytest.raises(HTTPException) as error:
        firebase_identity.get_verified_firebase_identity({"uid": "uid", "email": ""})
    assert error.value.status_code == 401


def test_optional_user_requires_valid_verified_firebase_identity(monkeypatch):
    def invalid(credentials):
        raise HTTPException(status_code=401, detail="invalid")
    monkeypatch.setattr(firebase_identity, "get_firebase_identity", invalid)
    with pytest.raises(HTTPException) as error:
        firebase_identity.get_optional_user(type("Credentials", (), {"credentials": "fake"})())
    assert error.value.status_code == 401


def test_onboarding_validates_actual_categories_and_persists_selection(monkeypatch):
    calls = []
    def execute(sql, params):
        calls.append((" ".join(sql.split()), params))
        if "SELECT DISTINCT category" in sql:
            return Result(rows=[{"category": "park"}, {"category": "museum"}])
        return Result()
    fake = TransactionTrackingConnection(execute)
    bind_connection(monkeypatch, fake)
    result = main.save_preferences(PreferencesRequest(categories=["park"], travel_style="friends", preferred_pace="relaxed", budget_preference="moderate"), {"id": 4})
    assert result["categories"] == ["park"]
    assert any("INSERT INTO public.user_preferences" in sql for sql, _ in calls)
    assert any("INSERT INTO public.user_interest_categories" in sql for sql, _ in calls)
    assert any("onboarding_complete=TRUE" in sql for sql, _ in calls)
    assert fake.transaction_statement_count == 0  # validation SELECT is in the same commit boundary


def test_onboarding_rejects_category_not_in_places(monkeypatch):
    bind_connection(monkeypatch, FakeConnection(lambda sql, params: Result(rows=[{"category": "park"}]) if "SELECT DISTINCT category" in sql else Result()))
    with pytest.raises(HTTPException) as error:
        main.save_preferences(PreferencesRequest(categories=["made_up_category"]), {"id": 4})
    assert error.value.status_code == 422
