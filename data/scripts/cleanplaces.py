
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW_FILE = ROOT / "data" / "raw" / "export.geojson"
OUTPUT_DIR = ROOT / "data" / "processed"

OUTPUT_FILE = OUTPUT_DIR / "pune_places_cleaned.geojson"
CSV_FILE = OUTPUT_DIR / "pune_places_cleaned.csv"
REPORT_FILE = OUTPUT_DIR / "cleaning_report.txt"


def first_nonempty(*values):
    """Return the first non-empty string."""
    for value in values:
        if value is not None and str(value).strip():
            return str(value).strip()
    return None


def classify_place(tags):
    """Assign a simple primary category from OSM tags."""
    if tags.get("tourism"):
        return {
            "museum": "museum",
            "gallery": "gallery",
            "viewpoint": "viewpoint",
            "attraction": "attraction",
            "artwork": "artwork",
            "zoo": "zoo",
            "theme_park": "theme_park",
        }.get(tags["tourism"], tags["tourism"])

    if tags.get("historic"):
        return "historic_site"

    if tags.get("leisure") in {"park", "garden", "nature_reserve"}:
        return tags["leisure"]

    if tags.get("amenity") in {"cafe", "restaurant"}:
        return tags["amenity"]

    if tags.get("amenity") == "place_of_worship":
        return "place_of_worship"

    if tags.get("amenity") == "arts_centre":
        return "arts_centre"

    return "other"


def main():
    if not RAW_FILE.exists():
        raise FileNotFoundError(
            f"Cannot find {RAW_FILE}. "
            "Place your original export at data/raw/export.geojson."
        )

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    with RAW_FILE.open("r", encoding="utf-8") as file:
        source = json.load(file)

    features = source.get("features", [])
    cleaned = []
    unnamed = []
    invalid = []
    seen_ids = set()
    duplicate_ids = 0
    duplicate_names = Counter()
    categories = Counter()

    for feature in features:
        properties = feature.get("properties") or {}
        tags = properties.get("tags") or properties
        geometry = feature.get("geometry") or {}
        coordinates = geometry.get("coordinates")

        osm_type = first_nonempty(
            properties.get("type"),
            feature.get("id", "").split("/")[0]
            if isinstance(feature.get("id"), str)
            else None,
        )

        raw_id = first_nonempty(
            properties.get("id"),
            feature.get("id"),
        )

        # Prefer the original OSM identifier if present.
        osm_id = first_nonempty(
            properties.get("osm_id"),
            properties.get("@id"),
            raw_id,
        )

        if not osm_id:
            invalid.append({"reason": "missing_osm_id"})
            continue

        unique_key = f"{osm_type or 'unknown'}:{osm_id}"

        if unique_key in seen_ids:
            duplicate_ids += 1
            continue
        seen_ids.add(unique_key)

        if (
            not isinstance(coordinates, list)
            or len(coordinates) < 2
        ):
            invalid.append({
                "id": unique_key,
                "reason": "missing_coordinates",
            })
            continue

        try:
            longitude = float(coordinates[0])
            latitude = float(coordinates[1])
        except (TypeError, ValueError):
            invalid.append({
                "id": unique_key,
                "reason": "non_numeric_coordinates",
            })
            continue

        if (
            not -180 <= longitude <= 180
            or not -90 <= latitude <= 90
        ):
            invalid.append({
                "id": unique_key,
                "reason": "coordinates_out_of_range",
            })
            continue

        name = first_nonempty(
            tags.get("name"),
            tags.get("name:en"),
        )

        category = classify_place(tags)

        record = {
            "osm_type": osm_type,
            "osm_id": osm_id,
            "name": name,
            "name_local": first_nonempty(tags.get("name:mr")),
            "category": category,
            "latitude": latitude,
            "longitude": longitude,
            "address": first_nonempty(
                tags.get("addr:full"),
                tags.get("addr:street"),
            ),
            "opening_hours": first_nonempty(
                tags.get("opening_hours")
            ),
            "website": first_nonempty(
                tags.get("website"),
                tags.get("contact:website"),
            ),
            "phone": first_nonempty(
                tags.get("phone"),
                tags.get("contact:phone"),
            ),
            "source": "OpenStreetMap",
            "source_tags": tags,
            "needs_review": not bool(name),
        }

        if not name:
            unnamed.append(record)
            continue

        cleaned.append(record)
        duplicate_names[name.casefold()] += 1
        categories[category] += 1

    # Write cleaned GeoJSON, retaining source tags in properties.
    output_features = []

    for record in cleaned:
        output_features.append({
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": [
                    record["longitude"],
                    record["latitude"],
                ],
            },
            "properties": record,
        })

    cleaned_geojson = {
        "type": "FeatureCollection",
        "features": output_features,
    }

    with OUTPUT_FILE.open("w", encoding="utf-8") as file:
        json.dump(
            cleaned_geojson,
            file,
            ensure_ascii=False,
            indent=2,
        )

    # CSV is useful for spreadsheet inspection.
    # Nested source_tags are serialized as JSON text.
    import csv

    columns = [
        "osm_type", "osm_id", "name", "name_local", "category",
        "latitude", "longitude", "address", "opening_hours",
        "website", "phone", "source", "needs_review", "source_tags",
    ]

    with CSV_FILE.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writeheader()

        for record in cleaned:
            row = record.copy()
            row["source_tags"] = json.dumps(
                row["source_tags"], ensure_ascii=False
            )
            writer.writerow(row)

    report = [
        "ROUTEWISE PLACE DATA CLEANING REPORT",
        "=" * 38,
        f"Input features: {len(features)}",
        f"Cleaned named places: {len(cleaned)}",
        f"Unnamed places held for review: {len(unnamed)}",
        f"Invalid records: {len(invalid)}",
        f"Duplicate source IDs skipped: {duplicate_ids}",
        "",
        "Named places by primary category:",
    ]

    report.extend(
        f"- {category}: {count}"
        for category, count in categories.most_common()
    )

    report.extend([
        "",
        "Repeated names (review candidates, not automatically removed):",
    ])

    repeated = [
        (name, count)
        for name, count in duplicate_names.items()
        if count > 1
    ]

    report.extend(
        f"- {name}: {count}"
        for name, count in sorted(repeated)
    )

    report.extend([
        "",
        f"Unnamed records are held in memory for review: {len(unnamed)}",
        "No source records were modified.",
        "Original OSM tags are retained for provenance and later enrichment.",
    ])

    REPORT_FILE.write_text("\n".join(report), encoding="utf-8")

    print("\n".join(report[:12]))
    print("\nFiles created:")
    print(f"- {OUTPUT_FILE}")
    print(f"- {CSV_FILE}")
    print(f"- {REPORT_FILE}")


if __name__ == "__main__":
    main()
