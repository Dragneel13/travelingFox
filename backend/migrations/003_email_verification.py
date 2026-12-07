"""Add verified-email state and hashed, expiring verification tokens."""


def apply(conn):
    conn.execute("ALTER TABLE public.users ADD COLUMN IF NOT EXISTS email_verified BOOLEAN")
    # Accounts that predate mandatory verification remain usable; new accounts default to unverified.
    conn.execute("UPDATE public.users SET email_verified=TRUE WHERE email_verified IS NULL")
    conn.execute("ALTER TABLE public.users ALTER COLUMN email_verified SET DEFAULT FALSE")
    conn.execute("ALTER TABLE public.users ALTER COLUMN email_verified SET NOT NULL")
    conn.execute("""
      CREATE TABLE IF NOT EXISTS public.email_verification_tokens (
        id BIGSERIAL PRIMARY KEY,
        user_id BIGINT NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
        token_hash CHAR(64) NOT NULL UNIQUE,
        expires_at TIMESTAMPTZ NOT NULL,
        consumed_at TIMESTAMPTZ,
        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
      )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS email_verification_user_idx ON public.email_verification_tokens(user_id, created_at DESC)")
