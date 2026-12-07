import httpx
from fastapi import HTTPException

from .config import settings


def parse_route_response(payload: dict) -> dict:
    routes = payload.get("routes") or []
    if payload.get("code") != "Ok" or not routes:
        raise HTTPException(status_code=422, detail="The routing provider could not find a drivable route for these places.")
    route = routes[0]
    geometry = route.get("geometry") or {}
    if geometry.get("type") != "LineString" or not geometry.get("coordinates"):
        raise HTTPException(status_code=502, detail="Routing provider returned no usable route geometry.")
    return {
        "geometry": geometry,
        "distance_meters": route["distance"],
        "duration_seconds": route["duration"],
        "legs": [
            {"distance_meters": leg.get("distance", 0), "duration_seconds": leg.get("duration", 0)}
            for leg in (route.get("legs") or [])
        ],
        "provider": "OSRM-compatible",
    }


async def get_route(points: list[tuple[float, float]]) -> dict:
    if len(points) < 2:
        raise HTTPException(status_code=422, detail="Choose a start and destination.")
    coordinates = ";".join(f"{lon},{lat}" for lon, lat in points)
    url = f"{settings.osrm_base_url.rstrip('/')}/route/v1/{settings.osrm_profile}/{coordinates}"
    try:
        async with httpx.AsyncClient(timeout=18) as client:
            response = await client.get(url, params={"overview": "full", "geometries": "geojson", "steps": "false"})
            response.raise_for_status()
            payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(status_code=502, detail=f"Routing provider unavailable: {exc}") from exc
    return parse_route_response(payload)


def get_route_sync(points: list[tuple[float, float]]) -> dict:
    """Blocking counterpart for FastAPI sync handlers running in its worker pool."""
    if len(points) < 2:
        raise HTTPException(status_code=422, detail="Choose a start and destination.")
    coordinates = ";".join(f"{lon},{lat}" for lon, lat in points)
    url = f"{settings.osrm_base_url.rstrip('/')}/route/v1/{settings.osrm_profile}/{coordinates}"
    try:
        with httpx.Client(timeout=18) as client:
            response = client.get(url, params={"overview":"full","geometries":"geojson","steps":"false"})
            response.raise_for_status()
            payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(status_code=502, detail=f"Routing provider unavailable: {exc}") from exc
    return parse_route_response(payload)

