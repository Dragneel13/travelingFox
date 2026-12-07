"""Create image metadata without replacing places or promoting unverified data."""


def apply(conn):
    row = conn.execute("""
        SELECT format_type(a.atttypid, a.atttypmod)
        FROM pg_attribute a JOIN pg_class t ON t.oid=a.attrelid
        JOIN pg_namespace n ON n.oid=t.relnamespace
        WHERE n.nspname='public' AND t.relname='places' AND a.attname='id' AND NOT a.attisdropped
    """).fetchone()
    if not row:
        raise RuntimeError("public.places(id) was not found; no schema changes were made")
    id_type = row[0]
    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS public.place_images (
          id BIGSERIAL PRIMARY KEY,
          place_id {id_type} NOT NULL REFERENCES public.places(id) ON DELETE CASCADE,
          image_url TEXT NOT NULL,
          source TEXT NOT NULL,
          attribution TEXT NOT NULL,
          license TEXT NOT NULL,
          license_url TEXT,
          is_primary BOOLEAN NOT NULL DEFAULT FALSE,
          verified_at TIMESTAMPTZ,
          verification_status TEXT NOT NULL DEFAULT 'unverified',
          created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          CONSTRAINT place_images_verification_status_check
            CHECK (verification_status IN ('unverified','verified','rejected'))
        )
    """)
    conn.execute("ALTER TABLE public.place_images ADD COLUMN IF NOT EXISTS license_url TEXT")
    conn.execute("ALTER TABLE public.place_images ADD COLUMN IF NOT EXISTS is_primary BOOLEAN NOT NULL DEFAULT FALSE")
    conn.execute("ALTER TABLE public.place_images ADD COLUMN IF NOT EXISTS verified_at TIMESTAMPTZ")
    conn.execute("ALTER TABLE public.place_images ADD COLUMN IF NOT EXISTS verification_status TEXT NOT NULL DEFAULT 'unverified'")
    conn.execute("""
      DO $$ BEGIN
        IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='place_images_verification_status_check') THEN
          ALTER TABLE public.place_images ADD CONSTRAINT place_images_verification_status_check
            CHECK (verification_status IN ('unverified','verified','rejected'));
        END IF;
      END $$
    """)
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS place_images_one_primary_per_place ON public.place_images(place_id) WHERE is_primary")
    conn.execute("CREATE INDEX IF NOT EXISTS place_images_place_id_idx ON public.place_images(place_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS place_images_verified_idx ON public.place_images(verified_at) WHERE verified_at IS NOT NULL")

