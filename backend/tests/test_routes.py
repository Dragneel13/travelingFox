from fastapi import HTTPException

from app import main
from app.routing import parse_route_response
from app.schemas import RouteRequest


def test_osrm_response_parser_keeps_geometry_and_metrics():
    result = parse_route_response({"code": "Ok", "routes": [{"distance": 8095.6, "duration": 472.1, "geometry": {"type": "LineString", "coordinates": [[73.85, 18.52], [73.9, 18.55]]}}]})
    assert result["geometry"]["type"] == "LineString"
    assert result["distance_meters"] == 8095.6
    assert result["duration_seconds"] == 472.1


def test_osrm_response_parser_rejects_missing_geometry():
    try:
        parse_route_response({"code": "Ok", "routes": [{"distance": 0, "duration": 0, "geometry": None}]})
    except HTTPException as error:
        assert error.status_code == 502
    else:
        raise AssertionError("route response without geometry was accepted")


def test_itinerary_rejects_duplicate_stops():
    try:
        main.ordered_itinerary_ids(RouteRequest(origin_id="a", destination_id="b", stop_ids=["a"]))
    except HTTPException as error:
        assert error.status_code == 422
    else:
        raise AssertionError("duplicate itinerary stop was accepted")


def test_itinerary_keeps_user_stop_order():
    ids = main.ordered_itinerary_ids(RouteRequest(origin_id="a", destination_id="b", stop_ids=["c", "d"]))
    assert ids == ["a", "c", "d", "b"]
