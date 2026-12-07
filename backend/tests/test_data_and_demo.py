import json
import runpy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_local_pune_dataset_has_valid_coordinates_and_real_categories():
    dataset = json.loads((ROOT / "data/processed/pune_places_cleaned.geojson").read_text(encoding="utf-8"))
    assert len(dataset["features"]) == 2326
    categories = set()
    for feature in dataset["features"]:
        props = feature["properties"]
        categories.add(props["category"])
        lon, lat = feature["geometry"]["coordinates"][:2]
        assert -180 <= lon <= 180
        assert -90 <= lat <= 90
    assert "park" in categories and "museum" in categories


def test_demo_trip_stops_resolve_to_existing_source_places_and_are_labelled():
    namespace = runpy.run_path(str(ROOT / "backend/scripts/seed_demo.py"))
    dataset = json.loads((ROOT / "data/processed/pune_places_cleaned.geojson").read_text(encoding="utf-8"))
    names = {(feature["properties"].get("name") or "").casefold() for feature in dataset["features"]}
    for trip in namespace["TRIPS"]:
        assert "demo" in trip["title"].casefold()
        assert "planned" in trip["description"].casefold() or "illustrative" in trip["description"].casefold()
        assert len(trip["places"]) >= 2
        assert all(place.casefold() in names for place in trip["places"])


def test_source_image_tags_are_references_not_direct_image_urls():
    dataset = json.loads((ROOT / "data/processed/pune_places_cleaned.geojson").read_text(encoding="utf-8"))
    refs = [feature["properties"].get("source_tags", {}) for feature in dataset["features"]]
    assert sum("wikimedia_commons" in tags for tags in refs) == 24
    assert sum("wikidata" in tags for tags in refs) == 23
    assert sum("image" in tags for tags in refs) == 0
