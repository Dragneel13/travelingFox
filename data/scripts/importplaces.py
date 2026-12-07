
import json
import os
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parents[2]
INPUT_FILE = ROOT / "data" / "processed" / "pune_places_cleaned.geojson"

DB_HOST = os.getenv("PGHOST", "127.0.0.1")
DB_PORT = int(os.getenv("PGPORT", "5433"))
DB_NAME = os.getenv("PGDATABASE", "travelingFox")
DB_USER = os.getenv("PGUSER", "postgres")


def main():
    if not INPUT_FILE.exists():
        raise FileNotFoundError(f"Dataset not found: {INPUT_FILE}")

    with INPUT_FILE.open("r", encoding="utf-8") as f:
        dataset = json.load(f)

    features = dataset.get("features", [])
    rows = []

    for feature in features:
        props = feature.get("properties") or {}
        geometry = feature.get("geometry") or {}
        coordinates = geometry.get("coordinates")

        if not isinstance(coordinates, list) or len(coordinates) < 2:
            continue

        name = props.get("name")
        osm_type = props.get("osm_type")
        osm_id = props.get("osm_id")

        if not name or not osm_type or not osm_id:
            continue

        rows.append((
            str(osm_type),
            str(osm_id),
            str(name),
            props.get("name_local"),
            props.get("category") or "other",
            float(coordinates[1]),
            float(coordinates[0]),
            props.get("address"),
            props.get("opening_hours"),
            props.get("website"),
            props.get("phone"),
            props.get("source") or "OpenStreetMap",
            Jsonb(props.get("source_tags") or {}),
        ))

    if not rows:
        raise ValueError("No valid named places found in the cleaned dataset.")

    # The password is requested securely and is not stored in this script.
    import getpass
    password = os.getenv("PGPASSWORD") or getpass.getpass(
        "PostgreSQL password for user postgres: "
    )

    connection_string = (
        f"host={DB_HOST} port={DB_PORT} dbname={DB_NAME} "
        f"user={DB_USER} password={password}"
    )

    sql = """
        INSERT INTO public.places (
            osm_type, osm_id, name, name_local, category,
            latitude, longitude, address, opening_hours,
            website, phone, source, source_tags
        )
        VALUES (
            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
        )
        ON CONFLICT (osm_type, osm_id) DO UPDATE SET
            name = EXCLUDED.name,
            name_local = EXCLUDED.name_local,
            category = EXCLUDED.category,
            latitude = EXCLUDED.latitude,
            longitude = EXCLUDED.longitude,
            address = EXCLUDED.address,
            opening_hours = EXCLUDED.opening_hours,
            website = EXCLUDED.website,
            phone = EXCLUDED.phone,
            source = EXCLUDED.source,
            source_tags = EXCLUDED.source_tags,
            updated_at = NOW()
    """

    with psycopg.connect(connection_string) as conn:
        with conn.cursor() as cur:
            cur.executemany(sql, rows)

        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM public.places")
            total = cur.fetchone()[0]

    print(f"Records processed: {len(rows)}")
    print(f"Total places in database: {total}")
    print("Import completed successfully.")


if __name__ == "__main__":
    main()
