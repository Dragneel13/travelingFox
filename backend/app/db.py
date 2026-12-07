from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row

from .config import settings


@contextmanager
def connection():
    conn = psycopg.connect(settings.database_url, connect_timeout=5, row_factory=dict_row)
    try:
        yield conn
    finally:
        conn.close()

