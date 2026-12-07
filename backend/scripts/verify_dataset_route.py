"""Exercise the live OSRM route and 1 km filter against the preserved GeoJSON dataset.

This is a provider/dataset smoke check only; it does not use or mutate PostgreSQL.
"""
import json
import os
from pathlib import Path
import sys

import httpx

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from app.spatial import distance_to_route
DATASET = ROOT / "data" / "processed" / "pune_places_cleaned.geojson"


def main():
    features = json.loads(DATASET.read_text(encoding="utf-8"))["features"]
    by_name = {}
    for feature in features:
        props = feature.get("properties") or {}
        by_name.setdefault(props.get("name"), (feature, props))
    origin, origin_props = by_name["Shaniwar Wada"]
    destination, destination_props = by_name["Aga Khan Palace"]
    coords = [origin["geometry"]["coordinates"], destination["geometry"]["coordinates"]]
    waypoints = ";".join(f"{point[0]},{point[1]}" for point in coords)
    base = os.getenv("OSRM_BASE_URL", "https://router.project-osrm.org").rstrip("/")
    profile = os.getenv("OSRM_PROFILE", "driving")
    response = httpx.get(
        f"{base}/route/v1/{profile}/{waypoints}",
        params={"overview": "full", "geometries": "geojson", "steps": "false"},
        timeout=20,
    )
    response.raise_for_status()
    payload = response.json()
    route = (payload.get("routes") or [None])[0]
    if payload.get("code") != "Ok" or not route or not route.get("geometry", {}).get("coordinates"):
        raise RuntimeError(f"Routing provider returned no usable route: {payload.get('code')}")
    geometry = route["geometry"]["coordinates"]
    nearby = []
    for feature in features:
        props = feature.get("properties") or {}
        if props.get("name") in {origin_props.get("name"), destination_props.get("name")}:
            continue
        point = feature.get("geometry", {}).get("coordinates")
        if not point:
            continue
        distance = distance_to_route(tuple(point), geometry)
        if distance <= 1000:
            nearby.append((round(distance), props.get("name")))
    nearby.sort()
    print(f"Provider: {base} ({profile})")
    print(f"Route: {origin_props['name']} to {destination_props['name']}")
    print(f"Distance: {route['distance']:.1f} m; duration: {route['duration']:.1f} s")
    print(f"Geometry: {route['geometry']['type']} with {len(geometry)} coordinates")
    print(f"Dataset records within 1,000 m of route: {len(nearby)}")
    print("Nearest records:")
    for distance, name in nearby[:10]:
        print(f"- {name}: {distance} m from route")


if __name__ == "__main__":
    main()
