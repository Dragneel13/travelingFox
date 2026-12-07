import os

import psycopg
import pytest

from app.config import settings

requires_database = pytest.mark.skipif(
    not os.getenv("DATABASE_URL") and not os.getenv("PGPASSWORD"),
    reason="Set DATABASE_URL or PGPASSWORD to run read-only database integration checks.",
)


@requires_database
def test_existing_places_table_and_records_are_readable():
    with psycopg.connect(settings.database_url, connect_timeout=4) as conn:
        columns = conn.execute("""
          SELECT column_name FROM information_schema.columns
          WHERE table_schema='public' AND table_name='places'
        """).fetchall()
        column_names = {row[0] for row in columns}
        assert {"id", "name", "category", "latitude", "longitude", "source_tags"} <= column_names
        count = conn.execute("SELECT COUNT(*) FROM public.places").fetchone()[0]
        assert count > 0
        invalid = conn.execute("""
          SELECT COUNT(*) FROM public.places
          WHERE latitude IS NULL OR longitude IS NULL OR latitude NOT BETWEEN -90 AND 90 OR longitude NOT BETWEEN -180 AND 180
        """).fetchone()[0]
        assert invalid == 0
        assert conn.execute("SELECT COUNT(DISTINCT category) FROM public.places WHERE category IS NOT NULL").fetchone()[0] > 0
