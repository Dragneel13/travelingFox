"""Keep user-uploaded route photos credited and under their uploader's rights."""


def apply(conn):
    conn.execute("""
      ALTER TABLE public.trip_photos
        ADD COLUMN IF NOT EXISTS license TEXT NOT NULL DEFAULT 'All rights reserved'
    """)
