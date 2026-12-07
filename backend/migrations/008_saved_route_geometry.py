"""Persist the route geometry confirmed at the time a route is published."""


def apply(conn):
    conn.execute("""
      ALTER TABLE public.trips
        ADD COLUMN IF NOT EXISTS route_geometry JSONB,
        ADD COLUMN IF NOT EXISTS route_distance_meters NUMERIC(12,2),
        ADD COLUMN IF NOT EXISTS route_duration_seconds NUMERIC(12,2)
    """)
