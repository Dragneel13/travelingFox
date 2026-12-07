from fastapi import HTTPException
import pytest

from app import main
from app.schemas import FriendRequest, FriendResponseRequest, TripCreateRequest
from test_phase1_auth import FakeConnection, Result, bind_connection


def test_friend_request_creates_pending_relationship(monkeypatch):
    calls = []
    def execute(sql, params):
        calls.append((" ".join(sql.split()), params))
        if "FROM public.users WHERE id=%s" in sql:
            return Result(row={"id": 2})
        if "FROM public.friendships" in sql:
            return Result()
        if "INSERT INTO public.friendships" in sql:
            return Result(row={"id": 31, "status": "pending"})
        return Result()
    bind_connection(monkeypatch, FakeConnection(execute))
    result = main.send_friend_request(FriendRequest(user_id=2), {"id": 1})
    assert result["status"] == "pending"
    assert any("INSERT INTO public.friendships" in sql for sql, _ in calls)


def test_friend_request_cannot_target_self():
    with pytest.raises(HTTPException) as error:
        main.send_friend_request(FriendRequest(user_id=1), {"id": 1})
    assert error.value.status_code == 422


def test_friends_feed_only_includes_demo_trips_after_accepting_demo_friend(monkeypatch):
    fake = FakeConnection(lambda sql, params: Result(rows=[]))
    bind_connection(monkeypatch, fake)
    assert main.friends_feed({"id": 1}) == []
    query, params = fake.statements[0]
    assert "t.visibility IN ('friends','public') AND EXISTS" in query
    assert "u.is_demo=TRUE) OR" not in query
    assert params == (1, 1, 1, 1)


def test_demo_friend_suggestions_are_labelled_and_include_trip_metadata(monkeypatch):
    row = {"id": 9, "display_name": "Ava (demo)", "travel_style": "friends", "preferred_pace": "relaxed", "interests": ["park"], "itinerary_count": 1}
    fake = FakeConnection(lambda sql, params: Result(rows=[row]))
    bind_connection(monkeypatch, fake)
    assert main.friend_suggestions({"id": 1}) == [row]
    query, params = fake.statements[0]
    assert "d.is_demo=TRUE" in query
    assert "NOT EXISTS" in query and "f.status='accepted'" in query
    assert params == (1, 1, 1)


def test_add_demo_friend_creates_an_accepted_relation(monkeypatch):
    def execute(sql, params):
        if "SELECT id FROM public.users WHERE id=%s AND is_demo=TRUE" in sql:
            return Result(row={"id": 9})
        if "SELECT id,status FROM public.friendships" in sql:
            return Result()
        return Result()
    fake = FakeConnection(execute)
    bind_connection(monkeypatch, fake)
    assert main.add_demo_friend(9, {"id": 1}) == {"added": True, "user_id": 9}
    insert = next((sql, params) for sql, params in fake.statements if "INSERT INTO public.friendships" in sql)
    assert "VALUES (%s,%s,'accepted')" in insert[0]
    assert insert[1] == (1, 9)


def test_incoming_request_can_be_accepted_by_recipient(monkeypatch):
    calls = []
    def execute(sql, params):
        calls.append((" ".join(sql.split()), params))
        return Result(row={"id": 44, "status": "accepted"}) if "UPDATE public.friendships" in sql else Result()
    bind_connection(monkeypatch, FakeConnection(execute))
    result = main.respond_friend_request(44, FriendResponseRequest(status="accepted"), {"id": 9})
    assert result["status"] == "accepted"
    sql, params = calls[0]
    assert "recipient_id=%s AND status='pending'" in sql
    assert params == ("accepted", 44, 9)


def test_trip_creation_preserves_order_and_uses_real_place_ids(monkeypatch):
    calls = []
    def execute(sql, params):
        normalized = " ".join(sql.split())
        calls.append((normalized, params))
        if "SELECT id::text AS id,name,latitude,longitude FROM public.places" in normalized:
            return Result(rows=[{"id": place_id,"name":f"Place {place_id}","latitude":18.5,"longitude":73.9} for place_id in params[0]])
        if "INSERT INTO public.trips" in normalized:
            return Result(row={"id": 72})
        if "INSERT INTO public.trip_stops" in normalized:
            return Result()
        return Result()
    bind_connection(monkeypatch, FakeConnection(execute))
    def route(points):
        assert points == [(73.9,18.5)] * 3
        return {"geometry":{"type":"LineString","coordinates":[[73.9,18.5],[73.91,18.51]]},"distance_meters":2100,"duration_seconds":400,"provider":"test"}
    monkeypatch.setattr(main, "get_route_sync", route)
    result = main.create_trip(TripCreateRequest(title="Saturday in Pune", visibility="friends", place_ids=["p1", "p2", "p3"]), {"id": 4})
    assert result["place_ids"] == ["p1", "p2", "p3"]
    stops = [params for sql, params in calls if "INSERT INTO public.trip_stops" in sql]
    assert [(row[1], row[2], row[3]) for row in stops] == [(0, "start", "p1"), (1, "intermediate", "p2"), (2, "end", "p3")]


def test_trip_creation_rejects_repeated_place_ids():
    with pytest.raises(HTTPException) as error:
        main.create_trip(TripCreateRequest(title="Duplicate", place_ids=["p1", "p1"]), {"id": 4})
    assert error.value.status_code == 422


def test_friends_feed_query_limits_content_to_accepted_friends(monkeypatch):
    seen = {}
    def execute(sql, params):
        seen["sql"] = " ".join(sql.split())
        seen["params"] = params
        return Result(rows=[])
    bind_connection(monkeypatch, FakeConnection(execute))
    assert main.friends_feed({"id": 12}) == []
    assert "t.visibility IN ('friends','public')" in seen["sql"]
    assert "u.is_demo=TRUE" not in seen["sql"]
    assert "f.status='accepted'" in seen["sql"]
    assert seen["params"] == (12, 12, 12, 12)


def test_private_trip_like_is_denied_without_backend_relationship_access(monkeypatch):
    seen = []
    def execute(sql, params):
        seen.append(" ".join(sql.split()))
        return Result()
    bind_connection(monkeypatch, FakeConnection(execute))
    with pytest.raises(HTTPException) as error:
        main.like_trip(55, {"id": 12})
    assert error.value.status_code == 404
    assert "f.status='accepted'" in seen[0]
    assert not any("INSERT INTO public.trip_likes" in query for query in seen)


def test_saved_place_insert_is_idempotent_and_user_scoped(monkeypatch):
    calls = []
    def execute(sql, params):
        calls.append((" ".join(sql.split()), params))
        return Result(row={"id": "p3"})
    bind_connection(monkeypatch, FakeConnection(execute))
    result = main.save_place("p3", {"id": 6})
    assert result == {"saved": True, "place_id": "p3"}
    sql, params = calls[0]
    assert "ON CONFLICT(user_id,place_id) DO NOTHING" in sql
    assert params == (6, "p3")
