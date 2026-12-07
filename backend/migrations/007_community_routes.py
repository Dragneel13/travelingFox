"""Add non-destructive follow, route reaction and user photo support."""


def apply(conn):
    conn.execute("ALTER TABLE public.trips DROP CONSTRAINT IF EXISTS trips_visibility_check")
    conn.execute("""
      ALTER TABLE public.trips
        ADD CONSTRAINT trips_visibility_check
          CHECK (visibility IN ('private','friends','followers','public'))
    """)
    conn.execute("""
      CREATE TABLE IF NOT EXISTS public.user_follows (
        follower_id BIGINT NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
        following_id BIGINT NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        PRIMARY KEY (follower_id, following_id),
        CONSTRAINT user_follows_not_self CHECK (follower_id <> following_id)
      );
      CREATE INDEX IF NOT EXISTS user_follows_following_idx ON public.user_follows(following_id, created_at DESC);

      CREATE TABLE IF NOT EXISTS public.trip_reactions (
        trip_id BIGINT NOT NULL REFERENCES public.trips(id) ON DELETE CASCADE,
        user_id BIGINT NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
        reaction TEXT NOT NULL CHECK (reaction IN ('heart','fire','clap')),
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        PRIMARY KEY (trip_id, user_id)
      );

      CREATE TABLE IF NOT EXISTS public.trip_photos (
        id BIGSERIAL PRIMARY KEY,
        trip_id BIGINT NOT NULL REFERENCES public.trips(id) ON DELETE CASCADE,
        owner_id BIGINT NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
        image_path TEXT NOT NULL,
        content_type TEXT NOT NULL CHECK (content_type IN ('image/jpeg','image/png','image/webp')),
        byte_size INTEGER NOT NULL CHECK (byte_size > 0 AND byte_size <= 8388608),
        caption VARCHAR(300),
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
      );
      CREATE INDEX IF NOT EXISTS trip_photos_trip_idx ON public.trip_photos(trip_id, created_at);
    """)
