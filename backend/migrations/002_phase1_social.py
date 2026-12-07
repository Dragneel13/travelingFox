"""Add Phase 1 account, preference, friendship, saved, trip and visit tables."""


def apply(conn):
    row = conn.execute("""
        SELECT format_type(a.atttypid, a.atttypmod)
        FROM pg_attribute a JOIN pg_class t ON t.oid=a.attrelid
        JOIN pg_namespace n ON n.oid=t.relnamespace
        WHERE n.nspname='public' AND t.relname='places' AND a.attname='id' AND NOT a.attisdropped
    """).fetchone()
    if not row:
        raise RuntimeError("public.places(id) was not found; migration aborted without creating social tables")
    place_id_type = row[0]

    conn.execute("""
      CREATE TABLE IF NOT EXISTS public.users (
        id BIGSERIAL PRIMARY KEY,
        display_name VARCHAR(80) NOT NULL,
        email VARCHAR(320) NOT NULL,
        password_hash TEXT,
        profile_image_url TEXT,
        onboarding_complete BOOLEAN NOT NULL DEFAULT FALSE,
        is_demo BOOLEAN NOT NULL DEFAULT FALSE,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
      );
      CREATE UNIQUE INDEX IF NOT EXISTS users_email_lower_unique ON public.users (LOWER(email));

      CREATE TABLE IF NOT EXISTS public.user_preferences (
        user_id BIGINT PRIMARY KEY REFERENCES public.users(id) ON DELETE CASCADE,
        travel_style TEXT CHECK (travel_style IN ('solo','friends','family','couple')),
        preferred_pace TEXT CHECK (preferred_pace IN ('relaxed','packed')),
        budget_preference TEXT,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
      );

      CREATE TABLE IF NOT EXISTS public.user_interest_categories (
        user_id BIGINT NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
        category TEXT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        PRIMARY KEY(user_id, category)
      );
      CREATE INDEX IF NOT EXISTS user_interest_category_idx ON public.user_interest_categories(category, user_id);

      CREATE TABLE IF NOT EXISTS public.auth_sessions (
        jti UUID PRIMARY KEY,
        user_id BIGINT NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
        expires_at TIMESTAMPTZ NOT NULL,
        revoked_at TIMESTAMPTZ,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
      );
      CREATE INDEX IF NOT EXISTS auth_sessions_user_idx ON public.auth_sessions(user_id);

      CREATE TABLE IF NOT EXISTS public.friendships (
        id BIGSERIAL PRIMARY KEY,
        requester_id BIGINT NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
        recipient_id BIGINT NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
        status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','accepted','rejected')),
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        CONSTRAINT friendships_not_self CHECK (requester_id <> recipient_id)
      );
      CREATE UNIQUE INDEX IF NOT EXISTS friendships_unique_pair ON public.friendships
        (LEAST(requester_id, recipient_id), GREATEST(requester_id, recipient_id));
      CREATE INDEX IF NOT EXISTS friendships_recipient_status_idx ON public.friendships(recipient_id,status);
      CREATE INDEX IF NOT EXISTS friendships_requester_status_idx ON public.friendships(requester_id,status);

      CREATE TABLE IF NOT EXISTS public.saved_places (
        user_id BIGINT NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
        place_id %s NOT NULL REFERENCES public.places(id) ON DELETE CASCADE,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        PRIMARY KEY(user_id, place_id)
      );
      CREATE INDEX IF NOT EXISTS saved_places_place_idx ON public.saved_places(place_id);

      CREATE TABLE IF NOT EXISTS public.trips (
        id BIGSERIAL PRIMARY KEY,
        owner_id BIGINT NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
        title VARCHAR(140) NOT NULL,
        description TEXT,
        status TEXT NOT NULL DEFAULT 'planned' CHECK (status IN ('planned','completed','cancelled')),
        visibility TEXT NOT NULL DEFAULT 'private' CHECK (visibility IN ('private','friends','public')),
        start_place_id %s REFERENCES public.places(id) ON DELETE SET NULL,
        end_place_id %s REFERENCES public.places(id) ON DELETE SET NULL,
        demo_key TEXT UNIQUE,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
      );
      CREATE INDEX IF NOT EXISTS trips_owner_created_idx ON public.trips(owner_id,created_at DESC);
      CREATE INDEX IF NOT EXISTS trips_visibility_created_idx ON public.trips(visibility,created_at DESC);

      CREATE TABLE IF NOT EXISTS public.trip_stops (
        id BIGSERIAL PRIMARY KEY,
        trip_id BIGINT NOT NULL REFERENCES public.trips(id) ON DELETE CASCADE,
        place_id %s NOT NULL REFERENCES public.places(id) ON DELETE RESTRICT,
        stop_order INTEGER NOT NULL CHECK (stop_order >= 0),
        stop_type TEXT NOT NULL CHECK (stop_type IN ('start','intermediate','end')),
        notes TEXT,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        UNIQUE(trip_id, stop_order)
      );
      CREATE INDEX IF NOT EXISTS trip_stops_place_idx ON public.trip_stops(place_id);

      CREATE TABLE IF NOT EXISTS public.trip_likes (
        trip_id BIGINT NOT NULL REFERENCES public.trips(id) ON DELETE CASCADE,
        user_id BIGINT NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        PRIMARY KEY(trip_id,user_id)
      );
      CREATE INDEX IF NOT EXISTS trip_likes_user_idx ON public.trip_likes(user_id);

      CREATE TABLE IF NOT EXISTS public.place_visits (
        id BIGSERIAL PRIMARY KEY,
        user_id BIGINT NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
        place_id %s NOT NULL REFERENCES public.places(id) ON DELETE CASCADE,
        visit_date DATE,
        notes TEXT,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
      );
      CREATE INDEX IF NOT EXISTS place_visits_user_place_idx ON public.place_visits(user_id,place_id);
    """ % (place_id_type, place_id_type, place_id_type, place_id_type, place_id_type))
