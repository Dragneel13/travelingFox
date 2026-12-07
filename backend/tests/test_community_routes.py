import pytest
from fastapi import HTTPException

from app import firebase_identity, main
from app.schemas import TripCreateRequest
from test_phase1_auth import FakeConnection, Result, bind_connection


def test_community_feed_includes_public_routes_and_routes_from_followed_people(monkeypatch):
    fake = FakeConnection(lambda sql, params: Result(rows=[]))
    bind_connection(monkeypatch, fake)
    assert main.community_routes({"id": 7}) == []
    query, params = fake.statements[0]
    assert "t.visibility='public'" in query
    assert "t.visibility='followers'" in query and "public.user_follows" in query
    assert "public.trip_photos" in query and "public.trip_reactions" in query
    assert params == (7, 7, 7, 7, 7, 7)


def test_follow_person_creates_idempotent_follow(monkeypatch):
    def execute(sql, params):
        if "SELECT id FROM public.users" in sql:
            return Result(row={"id": 9})
        return Result()

    fake = FakeConnection(execute)
    bind_connection(monkeypatch, fake)
    assert main.follow_person(9, {"id": 7}) == {"following": True, "user_id": 9}
    assert any("INSERT INTO public.user_follows" in sql and "ON CONFLICT DO NOTHING" in sql for sql, _ in fake.statements)


def test_follow_person_rejects_self_follow():
    with pytest.raises(HTTPException) as error:
        main.follow_person(7, {"id": 7})
    assert error.value.status_code == 422


def test_new_reaction_schema_accepts_only_supported_reactions():
    from app.schemas import TripReactionRequest
    assert TripReactionRequest(reaction="heart").reaction == "heart"
    with pytest.raises(ValueError):
        TripReactionRequest(reaction="thumbs-up")


def test_followers_visibility_is_supported_but_wishlist_routes_cannot_be_published():
    shared = TripCreateRequest(title="A Pune walk", visibility="followers", place_ids=["p1", "p2"])
    assert shared.visibility == "followers"
    wishlist = TripCreateRequest(title="Someday in Pune", visibility="public", status="wishlisted", place_ids=["p1", "p2"])
    with pytest.raises(HTTPException) as error:
        main.create_trip(wishlist, {"id": 7})
    assert error.value.status_code == 422


def test_uploaded_route_photo_mime_must_match_image_signature():
    assert main.valid_route_photo("image/jpeg", b"\xff\xd8\xffjpeg")
    assert main.valid_route_photo("image/png", b"\x89PNG\r\n\x1a\nbytes")
    assert main.valid_route_photo("image/webp", b"RIFFxxxxWEBPbytes")
    assert not main.valid_route_photo("image/jpeg", b"not really a jpeg")
    assert not main.valid_route_photo("image/svg+xml", b"<svg/>")


def test_create_and_update_trip_with_custom_legs(monkeypatch):
    from app.schemas import TripLeg, TripUpdateRequest
    calls = []
    def execute(sql, params):
        calls.append((sql, params))
        if "SELECT id::text AS id,name,latitude,longitude FROM public.places" in sql:
            return Result(rows=[
                {"id": "p1", "name": "Upper Depot", "latitude": 18.46, "longitude": 73.86},
                {"id": "p2", "name": "Swargate", "latitude": 18.50, "longitude": 73.85},
                {"id": "p3", "name": "Shivajinagar", "latitude": 18.53, "longitude": 73.85},
            ])
        if "INSERT INTO public.trips" in sql:
            return Result(row={"id": 101})
        if "SELECT id,owner_id FROM public.trips" in sql:
            return Result(row={"id": 101, "owner_id": 7})
        if "SELECT place_id::text AS place_id FROM public.trip_stops" in sql:
            return Result(rows=[{"place_id":"p1"},{"place_id":"p2"},{"place_id":"p3"}])
        if "SELECT t.id,t.owner_id" in sql:
            return Result(row={"id": 101, "title": "Pune Transit", "legs": [{"from_name": "Upper", "to_name": "Swargate", "mode": "auto", "cost_inr": 20}]})
        return Result()

    fake = FakeConnection(execute)
    bind_connection(monkeypatch, fake)
    monkeypatch.setattr(main, "get_route_sync", lambda pts: {
        "geometry": {"type": "LineString", "coordinates": [[73.86, 18.46], [73.85, 18.50], [73.85, 18.53]]},
        "distance_meters": 8000,
        "duration_seconds": 1200,
        "provider": "test"
    })

    legs = [
        TripLeg(from_name="Upper", to_name="Swargate", from_place_id="p1", to_place_id="p2", mode="auto", cost_inr=20, notes="Shared auto"),
        TripLeg(from_name="Swargate", to_name="Shivajinagar", from_place_id="p2", to_place_id="p3", mode="bus", cost_inr=20, notes="PMPML Route 24"),
    ]
    created = main.create_trip(TripCreateRequest(
        title="Upper to Shivajinagar",
        visibility="public",
        status="completed",
        place_ids=["p1", "p2", "p3"],
        legs=legs,
    ), {"id": 7})

    assert created["id"] == 101
    assert created["actual_transport_cost_inr"] == 40.0
    assert len(created["legs"]) == 2

    # Test update
    updated_legs = [
        TripLeg(from_name="Upper", to_name="Swargate", from_place_id="p1", to_place_id="p2", mode="auto", cost_inr=25, notes="Auto meter"),
        TripLeg(from_name="Swargate", to_name="Shivajinagar", from_place_id="p2", to_place_id="p3", mode="bus", cost_inr=20, notes="PMPML"),
    ]
    updated = main.update_my_trip(101, TripUpdateRequest(
        title="Upper to Shivajinagar Modified",
        legs=updated_legs,
    ), {"id": 7})
    assert updated["id"] == 101


def test_session_cookie_auth(monkeypatch):
    from starlette.requests import Request
    from app import firebase_identity
    monkeypatch.setattr(firebase_identity, "verify_firebase_session_cookie", lambda tok: {"uid": "u123", "email": "test@test.test", "email_verified": True})
    scope = {
        "type": "http",
        "headers": [(b"cookie", b"session_token=valid-cookie-token")],
    }
    req = Request(scope)
    identity = firebase_identity.get_firebase_identity(None, request=req)
    assert identity["uid"] == "u123"
    assert identity["_raw_token"] == "valid-cookie-token"


def test_unverified_firebase_claim_is_rejected():
    with pytest.raises(HTTPException) as error:
        firebase_identity.get_verified_firebase_identity({"uid": "u123", "email": "test@test.test", "email_verified": False})
    assert error.value.status_code == 403


def test_session_issues_httponly_strict_cookie_without_echoing_id_token(monkeypatch):
    from datetime import timedelta
    from fastapi import Response
    from firebase_admin import auth as firebase_auth
    issued = {}
    def make_cookie(token, expires_in, app):
        issued.update(token=token, expires_in=expires_in, app=app)
        return "signed-firebase-session-cookie"
    monkeypatch.setattr(firebase_auth, "create_session_cookie", make_cookie)
    monkeypatch.setattr(main, "get_firebase_admin_app", lambda: "firebase-app")
    response = Response()
    main.create_session(response, {"uid":"u123", "email":"a@b.test", "email_verified":True, "_raw_token":"one-time-id-token"})
    cookie = response.headers["set-cookie"]
    assert issued["token"] == "one-time-id-token"
    assert issued["expires_in"] == timedelta(days=5)
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie
    assert "signed-firebase-session-cookie" in cookie
    assert "one-time-id-token" not in cookie


def test_trip_leg_order_validation_rejects_non_adjacent_legs():
    legs = [{"from_name":"Upper", "to_name":"Shivajinagar", "from_place_id":"p1", "to_place_id":"p3", "mode":"auto", "cost_inr":20}]
    body = TripCreateRequest(title="Bad order", place_ids=["p1","p2","p3"], legs=legs)
    with pytest.raises(HTTPException) as error:
        main.create_trip(body, {"id": 3})
    assert error.value.status_code == 422


def test_normalize_trip_row_eliminates_nulls_and_builds_legs():
    legacy_row = {
        "id": 99,
        "owner_id": 4,
        "title": "Legacy Demo Route",
        "description": None,
        "status": "planned",
        "visibility": "public",
        "transport_mode": None,
        "estimated_transport_cost_inr": None,
        "actual_transport_cost_inr": None,
        "other_costs_inr": None,
        "route_distance_meters": None,
        "route_duration_seconds": None,
        "route_geometry": None,
        "legs": [],
        "stops": [
            {"id": "10", "name": "Upper Indira", "latitude": 18.468, "longitude": 73.864, "stop_order": 0, "stop_type": "start"},
            {"id": "20", "name": "Swargate", "latitude": 18.501, "longitude": 73.863, "stop_order": 1, "stop_type": "end"},
        ],
    }
    norm = main._normalize_trip_row(legacy_row)
    assert norm["route_distance_meters"] > 0
    assert norm["route_duration_seconds"] > 0
    assert norm["route_geometry"]["type"] == "LineString"
    assert len(norm["legs"]) == 1
    assert norm["legs"][0]["cost_inr"] > 0
    assert "Upper Indira" in norm["legs"][0]["instruction"]
    assert norm["estimated_transport_cost_inr"] is not None
    assert norm["other_costs_inr"] == 0.0
    assert norm["total_cost_inr"] > 0
    assert norm["transport_mode"] is not None


def test_suggested_transit_plans_provide_non_null_multimodal_navigation():
    from app.fare_estimates import build_suggested_transit_plans
    stops = [
        {"id": "1", "name": "Upper Indira Nagar", "latitude": 18.468, "longitude": 73.864},
        {"id": "2", "name": "Shivajinagar", "latitude": 18.531, "longitude": 73.848},
    ]
    route = {
        "distance_meters": 8500,
        "duration_seconds": 1500,
        "legs": [{"distance_meters": 8500, "duration_seconds": 1500}],
    }
    plans = build_suggested_transit_plans(stops, route, {"available": False})
    assert len(plans) >= 3
    for plan in plans:
        assert plan["total_cost_inr"] > 0
        assert len(plan["legs"]) >= 1
        assert plan["summary"]


@pytest.mark.anyio
async def test_find_matching_routes_ranks_exact_match_and_returns_suggestions(monkeypatch):
    from app.schemas import RouteFindRequest

    monkeypatch.setattr(main, "get_places_by_ids", lambda ids: {
        "p1": {"id": "p1", "name": "Upper Indira", "latitude": 18.468, "longitude": 73.864},
        "p3": {"id": "p3", "name": "Shivajinagar", "latitude": 18.531, "longitude": 73.848},
    })

    async def fake_get_route(points):
        return {
            "geometry": {"type": "LineString", "coordinates": [[73.864, 18.468], [73.848, 18.531]]},
            "distance_meters": 8500,
            "duration_seconds": 1400,
            "legs": [{"distance_meters": 8500, "duration_seconds": 1400}],
            "provider": "test",
        }

    monkeypatch.setattr(main, "get_route", fake_get_route)
    monkeypatch.setattr(main, "pmpml_route_estimate", lambda ordered: {"available": False, "legs": []})

    sample_trips = [
        {
            "id": 10,
            "owner_id": 5,
            "owner_name": "Rohan",
            "title": "Exact Transit Match",
            "description": "Bus then Metro",
            "status": "completed",
            "visibility": "public",
            "transport_mode": "multi_modal",
            "estimated_transport_cost_inr": 40,
            "actual_transport_cost_inr": 40,
            "other_costs_inr": 0,
            "route_distance_meters": 8800,
            "route_duration_seconds": 1600,
            "route_geometry": {"type": "LineString", "coordinates": [[73.864, 18.468], [73.863, 18.501], [73.848, 18.531]]},
            "like_count": 2,
            "reactions": {"heart": 3, "fire": 1, "clap": 0},
            "legs": [
                {"from_place_id": "p1", "to_place_id": "p2", "from_name": "Upper Indira", "to_name": "Swargate", "mode": "bus", "cost_inr": 20, "notes": "Take bus 24 (₹20)"},
                {"from_place_id": "p2", "to_place_id": "p3", "from_name": "Swargate", "to_name": "Shivajinagar", "mode": "metro", "cost_inr": 20, "notes": "Take Metro (₹20)"},
            ],
            "stops": [
                {"id": "p1", "name": "Upper Indira", "latitude": 18.468, "longitude": 73.864, "stop_order": 0, "stop_type": "start"},
                {"id": "p2", "name": "Swargate", "latitude": 18.501, "longitude": 73.863, "stop_order": 1, "stop_type": "intermediate"},
                {"id": "p3", "name": "Shivajinagar", "latitude": 18.531, "longitude": 73.848, "stop_order": 2, "stop_type": "end"},
            ],
        },
        {
            "id": 11,
            "owner_id": 6,
            "owner_name": "Meera",
            "title": "Far Away Route",
            "description": "Elsewhere",
            "status": "planned",
            "visibility": "public",
            "transport_mode": "pmpml_bus",
            "estimated_transport_cost_inr": 20,
            "other_costs_inr": 0,
            "route_distance_meters": 4000,
            "route_duration_seconds": 700,
            "route_geometry": {"type": "LineString", "coordinates": [[73.95, 18.60], [73.97, 18.62]]},
            "like_count": 0,
            "reactions": {"heart": 0, "fire": 0, "clap": 0},
            "legs": [],
            "stops": [
                {"id": "p9", "name": "Wagholi", "latitude": 18.60, "longitude": 73.95, "stop_order": 0, "stop_type": "start"},
                {"id": "p10", "name": "Kharadi", "latitude": 18.62, "longitude": 73.97, "stop_order": 1, "stop_type": "end"},
            ],
        },
    ]

    bind_connection(monkeypatch, FakeConnection(lambda sql, params: Result(rows=sample_trips)))
    res = await main.find_matching_routes(RouteFindRequest(origin_id="p1", destination_id="p3"), {"id": 7})
    assert len(res["matched_routes"]) == 1
    assert res["matched_routes"][0]["id"] == 10
    assert res["matched_routes"][0]["fit_label"] == "Exact Start & End Match"
    assert res["matched_routes"][0]["total_cost_inr"] == 40.0
    assert len(res["suggested_plans"]) >= 3
