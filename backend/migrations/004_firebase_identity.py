"""Add a nullable Firebase UID mapping without changing existing user rows."""


def apply(conn):
    conn.execute("ALTER TABLE public.users ADD COLUMN IF NOT EXISTS firebase_uid TEXT")
    conn.execute("""
      CREATE UNIQUE INDEX IF NOT EXISTS users_firebase_uid_unique
      ON public.users(firebase_uid)
      WHERE firebase_uid IS NOT NULL
    """)
