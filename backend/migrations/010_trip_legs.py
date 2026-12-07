"""Add legs JSONB column to public.trips for multi-leg transport breakdown."""


def apply(conn):
    conn.execute("""
      ALTER TABLE public.trips
        ADD COLUMN IF NOT EXISTS legs JSONB NOT NULL DEFAULT '[]'::jsonb
    """)
