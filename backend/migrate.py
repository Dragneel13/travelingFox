"""Apply numbered migrations once; every migration uses a single transaction."""
import importlib.util
from pathlib import Path

import psycopg

from app.config import settings

ROOT = Path(__file__).resolve().parent
MIGRATIONS = ROOT / "migrations"


def main():
    with psycopg.connect(settings.database_url, connect_timeout=5) as conn:
        base_table = conn.execute("SELECT to_regclass('public.places')").fetchone()[0]
        base_id = conn.execute("""
          SELECT 1 FROM pg_attribute a JOIN pg_class t ON t.oid=a.attrelid
          JOIN pg_namespace n ON n.oid=t.relnamespace
          WHERE n.nspname='public' AND t.relname='places' AND a.attname='id' AND NOT a.attisdropped
        """).fetchone()
        if not base_table or not base_id:
            raise RuntimeError("Expected existing public.places(id) is missing. No migration tracking or application tables were created.")
        conn.execute("""
          CREATE TABLE IF NOT EXISTS public.schema_migrations (
            version TEXT PRIMARY KEY,
            applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
          )
        """)
        conn.commit()
        for path in sorted(MIGRATIONS.glob("[0-9][0-9][0-9]_*.py")):
            version = path.stem
            if conn.execute("SELECT 1 FROM public.schema_migrations WHERE version=%s", (version,)).fetchone():
                print(f"skip {version} (already applied)")
                continue
            spec = importlib.util.spec_from_file_location(version, path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            try:
                with conn.transaction():
                    module.apply(conn)
                    conn.execute("INSERT INTO public.schema_migrations(version) VALUES (%s)", (version,))
            except Exception:
                conn.rollback()
                raise
            print(f"applied {version}")


if __name__ == "__main__":
    main()

