from psycopg2 import pool
from psycopg2.extras import RealDictCursor
from config import Config

_pool = None


def _get_pool():
    global _pool
    if _pool is None:
        _pool = pool.ThreadedConnectionPool(
            Config.DB_POOL_MIN,
            Config.DB_POOL_MAX,
            Config.DATABASE_URL,
        )
    return _pool


def get_connection():
    return _get_pool().getconn()


def query(sql, params=None, fetchone=False, fetchall=False, commit=False):
    """Small helper to avoid boilerplate in every route.
    Returns: an id from RETURNING id, a dict on fetchone, a list on fetchall, or None."""
    conn = get_connection()
    cursor = None
    try:
        cursor = conn.cursor(cursor_factory=RealDictCursor)
        cursor.execute(sql, params or ())
        result = None
        if fetchone:
            result = cursor.fetchone()
        elif fetchall:
            result = cursor.fetchall()
        elif commit and cursor.description:
            row = cursor.fetchone()
            if row:
                result = row.get("id", dict(row))
        if commit:
            conn.commit()
        return result
    except Exception:
        conn.rollback()
        raise
    finally:
        if cursor is not None:
            cursor.close()
        _get_pool().putconn(conn)
