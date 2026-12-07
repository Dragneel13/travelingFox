import pytest
from app import main
from app.schemas import Coordinates, RouteRequest

@pytest.mark.anyio
async def test_build_itinerary_with_custom_coordinates(monkeypatch):
    monkeypatch.setattr(main, "get_places_by_ids", lambda ids: {
        "101": {"id": "101", "name": "Stop 1", "latitude": 18.525, "longitude": 73.855},
        "102": {"id": "102", "name": "Dest", "latitude": 18.530, "longitude": 73.860},
    })
    
    async def mock_get_route(points):
        return {
            "geometry": {"type": "LineString", "coordinates": [[73.850, 18.520], [73.860, 18.530]]},
            "distance": 3200,
            "duration": 400,
            "distance_meters": 3200,
            "duration_seconds": 400,
            "provider": "test"
        }
    monkeypatch.setattr(main, "get_route", mock_get_route)
    monkeypatch.setattr(main, "search_places", lambda limit: [])
    monkeypatch.setattr(main, "pmpml_route_estimate", lambda ordered: {"available": False, "reason": "mocked in unit test"})

    req = RouteRequest(
        origin_coords=Coordinates(latitude=18.520, longitude=73.850, name="My Location"),
        destination_id="102",
        stop_ids=["101"],
    )
    result = await main.build_itinerary(req, False)
    assert len(result["stops"]) == 3
    assert result["stops"][0]["id"] == "current-location"
    assert result["stops"][0]["name"] == "My Location"
    assert result["route"]["distance_meters"] == 3200
