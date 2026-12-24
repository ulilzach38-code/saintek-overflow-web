"""
Database layer (Entity) for Saintek Overflow.
Supports both Supabase (PostgreSQL via DATABASE_URL) and local SQLite fallback.
Implements the 6 core ERD entities (USER, CATEGORY, QUESTION, ANSWER, VOTE, MODERATION)
plus supporting tables (REPORT, SESSION, NOTIFICATION).
"""

import hashlib
import os
import queue
import re
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timedelta
from typing import Any

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "saintek_overflow.db")
ENV_PATH = os.path.join(BASE_DIR, ".env")


def load_dotenv(env_path: str = ENV_PATH) -> None:
    """Load key=value pairs from .env into os.environ if not already set."""
    if not os.path.isfile(env_path):
        return
    with open(env_path, "r", encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value


load_dotenv()

# Optional PostgreSQL drivers for Supabase
_psycopg = None
_psycopg_dict_row = None
_psycopg2 = None
_psycopg2_extras = None

try:
    import psycopg as _psycopg  # type: ignore
    from psycopg.rows import dict_row as _psycopg_dict_row  # type: ignore
except ImportError:
    try:
        import psycopg2 as _psycopg2  # type: ignore
        import psycopg2.extras as _psycopg2_extras  # type: ignore
    except ImportError:
        pass


def _build_db_errors() -> tuple[type[BaseException], ...]:
    errs: list[type[BaseException]] = [sqlite3.Error]
    if _psycopg is not None:
        errs.append(_psycopg.Error)
    if _psycopg2 is not None:
        errs.append(_psycopg2.Error)
    return tuple(errs)


DBError = _build_db_errors()


def translate_qmarks_to_percent_s(sql: str) -> str:
    """Convert SQLite '?' placeholders to PostgreSQL '%s' outside string literals."""
    parts: list[str] = []
    in_single_quote = False
    i = 0
    while i < len(sql):
        ch = sql[i]
        if ch == "'":
            parts.append(ch)
            if in_single_quote and i + 1 < len(sql) and sql[i + 1] == "'":
                parts.append("'")
                i += 2
                continue
            in_single_quote = not in_single_quote
        elif ch == "?" and not in_single_quote:
            parts.append("%s")
        else:
            parts.append(ch)
        i += 1
    return "".join(parts)


class UnifiedCursor:
    def __init__(self, raw_cursor: Any, is_postgres: bool = False):
        self._cur = raw_cursor
        self._is_postgres = is_postgres

    @property
    def lastrowid(self) -> int | None:
        return getattr(self._cur, "lastrowid", None)

    def fetchone(self) -> Any:
        row = self._cur.fetchone()
        if row is None:
            return None
        return dict(row) if not isinstance(row, dict) else row

    def fetchall(self) -> list[dict[str, Any]]:
        rows = self._cur.fetchall()
        return [dict(r) if not isinstance(r, dict) else r for r in rows]


class UnifiedConnection:
    """Provides a consistent execute/commit/close interface for SQLite and Supabase PostgreSQL."""

    def __init__(self, raw_conn: Any, is_postgres: bool, pool_dsn: str | None = None, transactional: bool = False):
        self._conn = raw_conn
        self.is_postgres = is_postgres
        self._pool_dsn = pool_dsn
        self._transactional = transactional
        self._dirty = False
        self._closed = False

    def _reconnect_pg(self) -> None:
        try:
            self._conn.close()
        except Exception:
            pass
        self._conn = _open_raw_pg_conn(self._pool_dsn)
        _set_pg_autocommit(self._conn, not self._transactional)

    def _run_pg_cursor(self, pg_sql: str, params: tuple | list) -> Any:
        if _psycopg is not None:
            return self._conn.execute(pg_sql, params)
        cur = self._conn.cursor(cursor_factory=_psycopg2_extras.RealDictCursor)
        cur.execute(pg_sql, params)
        return cur

    def execute(self, sql: str, params: tuple | list = ()) -> UnifiedCursor:
        if self.is_postgres:
            pg_sql = translate_qmarks_to_percent_s(sql)
            try:
                cur = self._run_pg_cursor(pg_sql, params)
            except DBError:
                if self._pool_dsn and not self._dirty:
                    self._reconnect_pg()
                    cur = self._run_pg_cursor(pg_sql, params)
                else:
                    raise
            if self._transactional:
                self._dirty = True
            return UnifiedCursor(cur, is_postgres=True)

        cur = self._conn.execute(sql, params)
        return UnifiedCursor(cur, is_postgres=False)

    def executemany(self, sql: str, seq_of_params: list[tuple] | list[list]) -> None:
        if self.is_postgres:
            pg_sql = translate_qmarks_to_percent_s(sql)
            with self._conn.cursor() as cur:
                cur.executemany(pg_sql, seq_of_params)
            if self._transactional:
                self._dirty = True
            return
        self._conn.executemany(sql, seq_of_params)

    def executescript(self, sql_script: str) -> None:
        if self.is_postgres:
            statements = [s.strip() for s in sql_script.split(";") if s.strip()]
            for stmt in statements:
                self.execute(stmt)
            return
        self._conn.executescript(sql_script)

    def insert_returning(self, sql: str, params: tuple | list, pk_col: str) -> int:
        if self.is_postgres:
            clean_sql = sql.strip().rstrip(";")
            row = self.execute(f"{clean_sql} RETURNING {pk_col}", params).fetchone()
            return int(row[pk_col])
        cur = self.execute(sql, params)
        return int(cur.lastrowid)

    def commit(self) -> None:
        if self.is_postgres and not self._transactional:
            return
        self._conn.commit()
        self._dirty = False

    def rollback(self) -> None:
        if self.is_postgres and not self._transactional:
            return
        self._conn.rollback()
        self._dirty = False

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self.is_postgres and self._pool_dsn:
            _release_pg_conn(self._pool_dsn, self._conn, had_tx=self._dirty)
            return
        self._conn.close()


_PG_POOLS_LOCK = threading.Lock()
_PG_POOLS: dict[str, queue.LifoQueue] = {}

_READ_CACHE_LOCK = threading.Lock()
_READ_CACHE: dict[tuple[str, str], tuple[float, Any]] = {}


def cache_get(db_path: str, key: str) -> Any:
    """Return cached value for PostgreSQL reads, or None if missing/expired."""
    if not is_postgres_configured(db_path):
        return None
    now = time.monotonic()
    with _READ_CACHE_LOCK:
        entry = _READ_CACHE.get((db_path, key))
        if entry is None:
            return None
        expires_at, val = entry
        if now >= expires_at:
            _READ_CACHE.pop((db_path, key), None)
            return None
        return val


def cache_set(db_path: str, key: str, value: Any, ttl: float = 20.0) -> None:
    if not is_postgres_configured(db_path):
        return
    with _READ_CACHE_LOCK:
        _READ_CACHE[(db_path, key)] = (time.monotonic() + ttl, value)


def cache_invalidate(db_path: str, prefixes: tuple[str, ...] | None = None) -> None:
    """Clear cached entries (all or matching prefixes) immediately after mutations."""
    with _READ_CACHE_LOCK:
        if not prefixes:
            for k in [k for k in _READ_CACHE if k[0] == db_path]:
                _READ_CACHE.pop(k, None)
            return
        for k in [k for k in _READ_CACHE if k[0] == db_path and k[1].startswith(prefixes)]:
            _READ_CACHE.pop(k, None)


def _set_pg_autocommit(raw: Any, enabled: bool) -> None:
    if getattr(raw, "autocommit", None) != enabled:
        raw.autocommit = enabled


def _get_pg_pool(dsn: str) -> queue.LifoQueue:
    with _PG_POOLS_LOCK:
        pool = _PG_POOLS.get(dsn)
        if pool is None:
            pool = queue.LifoQueue(maxsize=6)
            _PG_POOLS[dsn] = pool
        return pool


def _open_raw_pg_conn(dsn: str) -> Any:
    if _psycopg is not None:
        return _psycopg.connect(dsn, row_factory=_psycopg_dict_row, autocommit=True, connect_timeout=10)
    if _psycopg2 is not None:
        conn = _psycopg2.connect(dsn, connect_timeout=10)
        conn.autocommit = True
        return conn
    raise RuntimeError(
        "DATABASE_URL terdeteksi untuk Supabase, tetapi driver PostgreSQL belum terpasang. "
        "Jalankan: pip install \"psycopg[binary]\""
    )


def _is_raw_pg_alive(raw: Any, last_used: float) -> bool:
    try:
        if getattr(raw, "closed", False):
            return False
        if time.monotonic() - last_used > 45:
            _set_pg_autocommit(raw, True)
            raw.execute("SELECT 1")
        return True
    except Exception:
        return False


def _acquire_pg_conn(dsn: str, transactional: bool = False) -> Any:
    pool = _get_pg_pool(dsn)
    while True:
        try:
            raw, last_used = pool.get_nowait()
        except queue.Empty:
            break
        if _is_raw_pg_alive(raw, last_used):
            _set_pg_autocommit(raw, not transactional)
            return raw
        try:
            raw.close()
        except Exception:
            pass
    raw = _open_raw_pg_conn(dsn)
    _set_pg_autocommit(raw, not transactional)
    return raw


def _release_pg_conn(dsn: str, raw: Any, had_tx: bool = False) -> None:
    try:
        if getattr(raw, "closed", False):
            return
        if had_tx:
            raw.rollback()
        _set_pg_autocommit(raw, True)
        pool = _get_pg_pool(dsn)
        pool.put_nowait((raw, time.monotonic()))
    except Exception:
        try:
            raw.close()
        except Exception:
            pass


def is_postgres_configured(db_path: str | None = None) -> bool:
    """Use PostgreSQL (Supabase) when DATABASE_URL is set and no explicit test SQLite path is passed."""
    if db_path and db_path != DB_PATH:
        return False
    return bool(os.environ.get("DATABASE_URL", "").strip())


def get_connection(db_path: str = DB_PATH, transactional: bool = False) -> UnifiedConnection:
    if is_postgres_configured(db_path):
        dsn = os.environ["DATABASE_URL"].strip()
        if "sslmode=" not in dsn and "localhost" not in dsn and "127.0.0.1" not in dsn:
            sep = "&" if "?" in dsn else "?"
            dsn = f"{dsn}{sep}sslmode=require"

        raw = _acquire_pg_conn(dsn, transactional=transactional)
        return UnifiedConnection(raw, is_postgres=True, pool_dsn=dsn, transactional=transactional)

    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return UnifiedConnection(conn, is_postgres=False, transactional=transactional)


def hash_password(password: str, salt: str | None = None) -> str:
    if salt is None:
        salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000).hex()
    return f"{salt}${digest}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, digest = stored_hash.split("$", 1)
        check = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000).hex()
        return secrets.compare_digest(check, digest)
    except ValueError:
        return False


SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    nim TEXT UNIQUE,
    prodi TEXT NOT NULL DEFAULT 'Teknik Informatika',
    email TEXT NOT NULL UNIQUE,
    password TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('mahasiswa', 'dosen', 'admin')),
    account_status TEXT NOT NULL DEFAULT 'active'
        CHECK(account_status IN ('active', 'nonaktif', 'suspended', 'deleted')),
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS categories (
    category_id INTEGER PRIMARY KEY AUTOINCREMENT,
    category_name TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS questions (
    question_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    category_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    tags TEXT NOT NULL DEFAULT '',
    image_url TEXT,
    status TEXT NOT NULL DEFAULT 'Open'
        CHECK(status IN ('Open', 'Answered', 'Resolved')),
    is_hidden INTEGER NOT NULL DEFAULT 0,
    edited_by_admin INTEGER NOT NULL DEFAULT 0,
    views INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (user_id) REFERENCES users(user_id),
    FOREIGN KEY (category_id) REFERENCES categories(category_id)
);

CREATE TABLE IF NOT EXISTS answers (
    answer_id INTEGER PRIMARY KEY AUTOINCREMENT,
    question_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    answer_text TEXT NOT NULL,
    image_url TEXT,
    score INTEGER NOT NULL DEFAULT 0,
    is_accepted INTEGER NOT NULL DEFAULT 0,
    confirmed_by INTEGER,
    is_hidden INTEGER NOT NULL DEFAULT 0,
    edited_by_admin INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (question_id) REFERENCES questions(question_id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);

CREATE TABLE IF NOT EXISTS answer_comments (
    comment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    answer_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    comment_text TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (answer_id) REFERENCES answers(answer_id) ON DELETE CASCADE,
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);

CREATE TABLE IF NOT EXISTS votes (
    vote_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    answer_id INTEGER NOT NULL,
    vote_type TEXT NOT NULL CHECK(vote_type IN ('upvote', 'downvote')),
    rating INTEGER NOT NULL DEFAULT 5 CHECK(rating BETWEEN 1 AND 5),
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE(user_id, answer_id),
    FOREIGN KEY (user_id) REFERENCES users(user_id),
    FOREIGN KEY (answer_id) REFERENCES answers(answer_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS moderations (
    moderation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    admin_id INTEGER NOT NULL,
    question_id INTEGER,
    answer_id INTEGER,
    action TEXT NOT NULL CHECK(action IN ('delete', 'edit', 'approve', 'suspend_user')),
    reason TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (admin_id) REFERENCES users(user_id),
    FOREIGN KEY (question_id) REFERENCES questions(question_id),
    FOREIGN KEY (answer_id) REFERENCES answers(answer_id)
);

CREATE TABLE IF NOT EXISTS reports (
    report_id INTEGER PRIMARY KEY AUTOINCREMENT,
    reporter_id INTEGER NOT NULL,
    question_id INTEGER,
    answer_id INTEGER,
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'resolved')),
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (reporter_id) REFERENCES users(user_id),
    FOREIGN KEY (question_id) REFERENCES questions(question_id),
    FOREIGN KEY (answer_id) REFERENCES answers(answer_id)
);

CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS notifications (
    notification_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    message TEXT NOT NULL,
    question_id INTEGER,
    is_read INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);
"""


POSTGRES_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id SERIAL PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    nim TEXT UNIQUE,
    prodi TEXT NOT NULL DEFAULT 'Teknik Informatika',
    email TEXT NOT NULL UNIQUE,
    password TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('mahasiswa', 'dosen', 'admin')),
    account_status TEXT NOT NULL DEFAULT 'active'
        CHECK(account_status IN ('active', 'nonaktif', 'suspended', 'deleted')),
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS categories (
    category_id SERIAL PRIMARY KEY,
    category_name TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS questions (
    question_id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(user_id),
    category_id INTEGER NOT NULL REFERENCES categories(category_id),
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    tags TEXT NOT NULL DEFAULT '',
    image_url TEXT,
    status TEXT NOT NULL DEFAULT 'Open'
        CHECK(status IN ('Open', 'Answered', 'Resolved')),
    is_hidden SMALLINT NOT NULL DEFAULT 0,
    edited_by_admin SMALLINT NOT NULL DEFAULT 0,
    views INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS answers (
    answer_id SERIAL PRIMARY KEY,
    question_id INTEGER NOT NULL REFERENCES questions(question_id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(user_id),
    answer_text TEXT NOT NULL,
    image_url TEXT,
    score INTEGER NOT NULL DEFAULT 0,
    is_accepted SMALLINT NOT NULL DEFAULT 0,
    confirmed_by INTEGER REFERENCES users(user_id) ON DELETE SET NULL,
    is_hidden SMALLINT NOT NULL DEFAULT 0,
    edited_by_admin SMALLINT NOT NULL DEFAULT 0,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS answer_comments (
    comment_id SERIAL PRIMARY KEY,
    answer_id INTEGER NOT NULL REFERENCES answers(answer_id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(user_id),
    comment_text TEXT NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS votes (
    vote_id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(user_id),
    answer_id INTEGER NOT NULL REFERENCES answers(answer_id) ON DELETE CASCADE,
    vote_type TEXT NOT NULL CHECK(vote_type IN ('upvote', 'downvote')),
    rating SMALLINT NOT NULL DEFAULT 5 CHECK(rating BETWEEN 1 AND 5),
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(user_id, answer_id)
);

CREATE TABLE IF NOT EXISTS moderations (
    moderation_id SERIAL PRIMARY KEY,
    admin_id INTEGER NOT NULL REFERENCES users(user_id),
    question_id INTEGER REFERENCES questions(question_id),
    answer_id INTEGER REFERENCES answers(answer_id),
    action TEXT NOT NULL CHECK(action IN ('delete', 'edit', 'approve', 'suspend_user')),
    reason TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS reports (
    report_id SERIAL PRIMARY KEY,
    reporter_id INTEGER NOT NULL REFERENCES users(user_id),
    question_id INTEGER REFERENCES questions(question_id),
    answer_id INTEGER REFERENCES answers(answer_id),
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'resolved')),
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    expires_at TIMESTAMP NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS notifications (
    notification_id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    message TEXT NOT NULL,
    question_id INTEGER REFERENCES questions(question_id) ON DELETE SET NULL,
    is_read SMALLINT NOT NULL DEFAULT 0,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def _ensure_schema_migrations(conn: UnifiedConnection) -> None:
    """Apply compatible role and optional-column migrations to existing databases."""
    if conn.is_postgres:
        conn.execute("UPDATE users SET role = 'mahasiswa' WHERE role = 'tutor'")
        conn.execute("ALTER TABLE users DROP CONSTRAINT IF EXISTS users_role_check")
        conn.execute(
            "ALTER TABLE users ADD CONSTRAINT users_role_check "
            "CHECK(role IN ('mahasiswa', 'dosen', 'admin'))"
        )
    else:
        users_schema = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'users'"
        ).fetchone()["sql"]
        if "'tutor'" in users_schema or "'dosen'" not in users_schema:
            conn.execute("PRAGMA foreign_keys = OFF")
            try:
                conn.executescript(
                    """
                    BEGIN IMMEDIATE;
                    CREATE TABLE users_migrated (
                        user_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        username TEXT NOT NULL UNIQUE,
                        full_name TEXT NOT NULL,
                        nim TEXT UNIQUE,
                        prodi TEXT NOT NULL DEFAULT 'Teknik Informatika',
                        email TEXT NOT NULL UNIQUE,
                        password TEXT NOT NULL,
                        role TEXT NOT NULL CHECK(role IN ('mahasiswa', 'dosen', 'admin')),
                        account_status TEXT NOT NULL DEFAULT 'active'
                            CHECK(account_status IN ('active', 'nonaktif', 'suspended', 'deleted')),
                        created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
                    );
                    INSERT INTO users_migrated
                    SELECT user_id, username, full_name, nim, prodi, email, password,
                           CASE WHEN role = 'tutor' THEN 'mahasiswa' ELSE role END,
                           account_status, created_at
                    FROM users;
                    DROP TABLE users;
                    ALTER TABLE users_migrated RENAME TO users;
                    COMMIT;
                    """
                )
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.execute("PRAGMA foreign_keys = ON")

    if conn.is_postgres:
        conn.execute("ALTER TABLE notifications ADD COLUMN IF NOT EXISTS question_id INTEGER REFERENCES questions(question_id) ON DELETE SET NULL")
    else:
        notification_cols = [r["name"] for r in conn.execute("PRAGMA table_info(notifications)").fetchall()]
        if "question_id" not in notification_cols:
            conn.execute("ALTER TABLE notifications ADD COLUMN question_id INTEGER")

    for table_name in ("questions", "answers"):
        if conn.is_postgres:
            conn.execute(f"ALTER TABLE {table_name} ADD COLUMN IF NOT EXISTS image_url TEXT")
        else:
            cols = [r["name"] for r in conn.execute(f"PRAGMA table_info({table_name})").fetchall()]
            if "image_url" not in cols:
                conn.execute(f"ALTER TABLE {table_name} ADD COLUMN image_url TEXT")

    if conn.is_postgres:
        conn.execute("ALTER TABLE votes ADD COLUMN IF NOT EXISTS rating SMALLINT")
        conn.execute(
            "UPDATE votes SET rating = CASE WHEN vote_type = 'downvote' THEN 1 ELSE 5 END WHERE rating IS NULL"
        )
    else:
        v_cols = [r["name"] for r in conn.execute("PRAGMA table_info(votes)").fetchall()]
        if "rating" not in v_cols:
            conn.execute("ALTER TABLE votes ADD COLUMN rating INTEGER")
            conn.execute(
                "UPDATE votes SET rating = CASE WHEN vote_type = 'downvote' THEN 1 ELSE 5 END WHERE rating IS NULL"
            )

    if conn.is_postgres:
        conn.execute("ALTER TABLE answers ADD COLUMN IF NOT EXISTS confirmed_by INTEGER REFERENCES users(user_id) ON DELETE SET NULL")
    else:
        answer_cols = [r["name"] for r in conn.execute("PRAGMA table_info(answers)").fetchall()]
        if "confirmed_by" not in answer_cols:
            conn.execute("ALTER TABLE answers ADD COLUMN confirmed_by INTEGER REFERENCES users(user_id) ON DELETE SET NULL")

    if conn.is_postgres:
        conn.execute("""CREATE TABLE IF NOT EXISTS answer_comments (
            comment_id SERIAL PRIMARY KEY,
            answer_id INTEGER NOT NULL REFERENCES answers(answer_id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(user_id),
            comment_text TEXT NOT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
    else:
        conn.execute("""CREATE TABLE IF NOT EXISTS answer_comments (
            comment_id INTEGER PRIMARY KEY AUTOINCREMENT,
            answer_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            comment_text TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
            FOREIGN KEY (answer_id) REFERENCES answers(answer_id) ON DELETE CASCADE,
            FOREIGN KEY (user_id) REFERENCES users(user_id)
        )""")


def _is_pg_schema_ready(conn: UnifiedConnection) -> bool:
    try:
        row = conn.execute(
            """
            SELECT
                to_regclass('public.users') IS NOT NULL AS has_users,
                to_regclass('public.notifications') IS NOT NULL AS has_notif,
                EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = 'votes' AND column_name = 'rating'
                ) AS has_rating,
                EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = 'questions' AND column_name = 'image_url'
                ) AS has_q_img,
                EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = 'answers' AND column_name = 'image_url'
                ) AS has_a_img
            """
        ).fetchone()
        if not row or not (row["has_users"] and row["has_notif"] and row["has_rating"] and row["has_q_img"] and row["has_a_img"]):
            return False
        has_seed = conn.execute("SELECT 1 FROM users LIMIT 1").fetchone()
        return has_seed is not None
    except Exception:
        return False


def init_db(db_path: str = DB_PATH) -> None:
    conn = get_connection(db_path)
    try:
        if conn.is_postgres and _is_pg_schema_ready(conn):
            _ensure_schema_migrations(conn)
            conn.commit()
            return
        conn.executescript(POSTGRES_SCHEMA if conn.is_postgres else SQLITE_SCHEMA)
        _ensure_schema_migrations(conn)
        conn.commit()
        seed_data(conn)
    finally:
        conn.close()


def seed_data(conn: UnifiedConnection) -> None:
    existing = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()["cnt"]
    if existing > 0:
        return

    now = datetime.now()

    def ts(hours_ago: int) -> str:
        return (now - timedelta(hours=hours_ago)).strftime("%Y-%m-%d %H:%M:%S")

    users = [
        ("ulil.ahmad", "Ulil Amrizach Ahmad", "1251420130", "Teknik Informatika", "ulil@saintek.uinjkt.ac.id", hash_password("mahasiswa123"), "mahasiswa", "active", ts(120)),
        ("zahra.ayudi", "Zahratunnida Ayudi", "1251420032", "Teknik Informatika", "zahra@saintek.uinjkt.ac.id", hash_password("mahasiswa123"), "mahasiswa", "active", ts(115)),
        ("nafisyatul.az", "Nafisyatul Nur Azahra", "1251420001", "Teknik Informatika", "nafisyatul@saintek.uinjkt.ac.id", hash_password("mahasiswa123"), "mahasiswa", "active", ts(110)),
        ("hanif.ihsan", "Muhammad Hanif Ihsanullah", "1251420074", "Teknik Informatika", "hanif@saintek.uinjkt.ac.id", hash_password("mahasiswa123"), "mahasiswa", "active", ts(105)),
        ("dewi.khairani", "Dr. Dewi Khairani, M.Sc.", "NIP19850101", "Teknik Informatika", "dewi.khairani@uinjkt.ac.id", hash_password("dosen123"), "dosen", "active", ts(100)),
        ("admin.saintek", "Administrator Saintek", "ADM001", "Fakultas Sains & Teknologi", "admin@saintek.uinjkt.ac.id", hash_password("admin123"), "admin", "active", ts(130)),
        ("budi.nonaktif", "Budi Santoso", "1251420199", "Sistem Informasi", "budi@saintek.uinjkt.ac.id", hash_password("mahasiswa123"), "mahasiswa", "suspended", ts(90)),
    ]
    conn.executemany(
        """
        INSERT INTO users (username, full_name, nim, prodi, email, password, role, account_status, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        users,
    )

    categories = [
        "Rekayasa Perangkat Lunak",
        "Algoritma & Struktur Data",
        "Basis Data",
        "Kalkulus & Matematika Diskrit",
        "Jaringan Komputer",
        "Pemrograman Web",
        "Kecerdasan Buatan",
    ]
    conn.executemany("INSERT INTO categories (category_name) VALUES (?)", [(c,) for c in categories])

    questions = [
        (
            1, 4,
            "Bagaimana cara menyelesaikan rumus integral parsial untuk fungsi eksponensial dan trigonometri?",
            "Saya masih bingung saat mengerjakan soal Kalkulus II: integral dari e^x * sin(x) dx. Ketika memakai rumus integral parsial dua kali, bentuknya kembali lagi ke soal awal. Bagaimana langkah aljabar untuk memindahkan suku tersebut agar mendapatkan hasil akhirnya?",
            "kalkulus,integral parsial,matematika",
            "Resolved", 0, 0, 48, ts(72)
        ),
        (
            2, 1,
            "Perbedaan mendasar antara Sequence Diagram dan Activity Diagram pada perancangan RPL",
            "Dalam menyusun dokumen SKPL / Perancangan Sistem mata kuliah Rekayasa Perangkat Lunak, kapan kita sebaiknya memakai Sequence Diagram dan kapan Activity Diagram? Apakah keduanya menggambarkan alur yang sama atau fokusnya berbeda?",
            "uml,rpl,sequence diagram,activity diagram",
            "Answered", 0, 0, 35, ts(48)
        ),
        (
            1, 3,
            "Cara menentukan kardinalitas 1:N dan M:N pada Entity Relationship Diagram (ERD)",
            "Pada kasus sistem forum tanya jawab seperti Saintek Overflow, relasi antara User dan Vote itu sebaiknya dibuat entitas tersendiri dengan dua relasi 1:N atau cukup relasi M:N langsung antara User dan Answer?",
            "erd,database,normalisasi,sql",
            "Answered", 0, 0, 29, ts(30)
        ),
        (
            2, 2,
            "Analisis kompleksitas waktu QuickSort pada kasus terburuk (Worst Case) dan cara menghindarinya",
            "Dosen menjelaskan bahwa QuickSort rata-rata berjalan O(n log n), tetapi bisa turun menjadi O(n^2). Mengapa hal itu bisa terjadi pada array yang sudah terurut, dan strategi pemilihan pivot apa yang paling efektif?",
            "algoritma,quicksort,kompleksitas",
            "Open", 0, 0, 14, ts(12)
        ),
        (
            1, 5,
            "Perbedaan cara kerja TCP Three-Way Handshake dengan UDP pada komunikasi jaringan",
            "Mengapa aplikasi video streaming lebih memilih UDP daripada TCP padahal TCP menjamin paket sampai secara berurutan? Mohon penjelasannya terkait header dan latensi.",
            "jaringan,tcp,udp,protokol",
            "Open", 0, 0, 11, ts(5)
        ),
        (
            7, 6,
            "Jual jasa joki tugas UTS dan skripsi murah meriah hubungi WA 0812xxx",
            "Halo teman-teman yang sibuk dan tidak sempat mengerjakan tugas kuliah RPL atau pemrograman, kami menerima jasa joki cepat dan aman.",
            "iklan,jasa",
            "Open", 0, 0, 4, ts(2)
        ),
        (
            1, 6,
            "Bagaimana memilih struktur komponen pada aplikasi web berbasis Flask?",
            "Saya merancang aplikasi Flask dan bingung membagi route, logika bisnis, serta akses database agar kode tidak terlalu bercampur.",
            "flask,web,rpl,arsitektur",
            "Answered", 0, 0, 8, ts(1)
        ),
        (
            1, 1,
            "Bagaimana menyusun use case dan activity diagram yang konsisten?",
            "Use case yang saya buat berbeda urutan langkahnya dengan activity diagram. Bagaimana memastikan aktor, tujuan, dan alur alternatif tetap konsisten?",
            "uml,rpl,use case,activity diagram",
            "Answered", 0, 0, 7, ts(1)
        ),
        (
            1, 3,
            "Kapan indeks database perlu ditambahkan pada tabel dengan data besar?",
            "Saya memiliki tabel dengan banyak data dan query lambat pada kolom WHERE dan JOIN. Kapan indeks layak ditambahkan dan apa dampaknya pada penulisan data?",
            "database,indeks,query,normalisasi",
            "Answered", 0, 0, 9, ts(1)
        ),
        (
            1, 2,
            "Strategi optimasi mana yang efektif untuk array hampir terurut pada QuickSort?",
            "QuickSort pada array hampir terurut kadang menghasilkan partisi timpang. Strategi pemilihan pivot dan optimasi apa yang dapat digunakan?",
            "algoritma,quicksort,pivot",
            "Answered", 0, 0, 6, ts(1)
        ),
        (
            1, 5,
            "Kapan TCP lebih tepat digunakan dibanding UDP?",
            "Saya membandingkan TCP dan UDP untuk aplikasi transfer file dan streaming. Dalam kondisi apa TCP menjadi pilihan yang lebih tepat?",
            "jaringan,tcp,udp",
            "Answered", 0, 0, 5, ts(1)
        ),
        (
            1, 6,
            "Apa perbedaan PUT dan PATCH pada REST API?",
            "Saat membuat endpoint untuk memperbarui profil pengguna, kapan sebaiknya memakai PUT dan kapan memakai PATCH?",
            "rest api,http,web",
            "Answered", 0, 0, 8, ts(1)
        ),
        (
            2, 3,
            "Bagaimana menentukan bentuk normal yang tepat untuk sebuah tabel?",
            "Saya menemui tabel dengan ketergantungan antar kolom yang berulang. Bagaimana cara menentukan apakah tabel sudah memenuhi 1NF, 2NF, atau 3NF?",
            "database,normalisasi,1nf,3nf",
            "Answered", 0, 0, 7, ts(1)
        ),
        (
            1, 1,
            "Kapan sequence diagram diperlukan dalam perancangan sistem?",
            "Saya sedang menyusun rancangan sistem dan belum yakin kapan sequence diagram memberi informasi yang tidak cukup dijelaskan use case atau activity diagram.",
            "uml,sequence diagram,rpl",
            "Answered", 0, 0, 6, ts(1)
        ),
        (
            2, 2,
            "Apa perbedaan hashing dan encryption pada penyimpanan password?",
            "Dalam menyimpan password akun, kapan hashing digunakan dan apa bedanya dari encryption? Apakah password perlu didekripsi kembali?",
            "algoritma,keamanan,password,hashing",
            "Answered", 0, 0, 10, ts(1)
        ),
    ]
    conn.executemany(
        """
        INSERT INTO questions (user_id, category_id, title, description, tags, status, is_hidden, edited_by_admin, views, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        questions,
    )

    answers = [
        (
            1, 3,
            "Kunci dari integral berulang seperti ∫ e^x sin(x) dx adalah teknik pemisalan I = ∫ e^x sin(x) dx.\n\nLangkahnya:\n1. Lakukan integral parsial pertama (u = sin(x), dv = e^x dx) -> I = e^x sin(x) - ∫ e^x cos(x) dx.\n2. Lakukan integral parsial kedua pada suku integral terakhir (u = cos(x), dv = e^x dx) -> I = e^x sin(x) - [e^x cos(x) + ∫ e^x sin(x) dx].\n3. Karena bentuk ∫ e^x sin(x) dx muncul lagi sebagai -I, pindahkan ke ruas kiri:\n   2I = e^x (sin(x) - cos(x))\n   I = 1/2 e^x (sin(x) - cos(x)) + C.",
            5, 1, 0, 0, ts(70)
        ),
        (
            1, 4,
            "Sebagai tambahan tips: kamu juga bisa memakai aturan LIATE (Logaritma, Invers trigonometri, Aljabar, Trigonometri, Eksponensial) atau metode tabel (DI method) agar tanda plus-minus pada integral parsial berulang tidak tertukar.",
            2, 0, 0, 0, ts(68)
        ),
        (
            2, 5,
            "Keduanya saling melengkapi namun punya sudut pandang berbeda:\n- Activity Diagram memodelkan alur kerja (workflow) atau proses bisnis dari langkah ke langkah beserta percabangan keputusan (decision) dan aktivitas paralel.\n- Sequence Diagram memodelkan interaksi antar objek/komponen sistem (Boundary, Control, Entity) secara kronologis berdasarkan urutan waktu pengiriman pesan (message passing).",
            4, 0, 0, 0, ts(45)
        ),
        (
            3, 4,
            "Sangat disarankan menjadikan VOTE sebagai entitas terpisah dengan relasi 1:N dari USER dan 1:N dari ANSWER. Alasannya karena kita perlu menyimpan atribut tambahan pada relasi tersebut seperti vote_type (upvote/downvote) dan created_at, serta menjaga integritas 1 user hanya memberi 1 vote per jawaban.",
            3, 0, 0, 0, ts(25)
        ),
        (7, 3, "Arsitektur Flask dapat dipisahkan menjadi route/controller untuk HTTP, service untuk aturan bisnis, dan repository/database untuk akses data. Pemisahan ini membuat fitur lebih mudah diuji, dipelihara, dan dikembangkan.", 0, 0, 0, 0, ts(1)),
        (8, 3, "Use case dan activity diagram sebaiknya disusun dari proses yang sama. Pastikan aktor dan tujuan use case dipakai sebagai konteks, sedangkan langkah, percabangan, dan alur alternatif activity diagram menjelaskan urutan aktivitas secara lebih rinci.", 0, 0, 0, 0, ts(1)),
        (9, 3, "Indeks perlu dipertimbangkan pada kolom yang sering digunakan WHERE, JOIN, atau ORDER BY dan memiliki tingkat selektivitas yang membantu. Sebelum menambah indeks, periksa query plan, ukuran tabel, dan dampaknya terhadap biaya penulisan.", 0, 0, 0, 0, ts(1)),
        (10, 3, "Untuk array hampir terurut, median-of-three atau random pivot dapat mengurangi risiko partisi sangat timpang. Pada partisi kecil, insertion sort juga dapat digunakan sebagai optimasi tambahan, tetapi algoritma hibrida dan analisis kasus tetap perlu dipertimbangkan.", 0, 0, 0, 0, ts(1)),
        (11, 3, "TCP lebih tepat ketika integritas, urutan, dan penerimaan lengkap data prioritas, seperti transfer file. UDP lebih tepat ketika latensi atau respons waktu nyata lebih penting daripada kehilangan sebagian kecil paket, seperti beberapa aplikasi streaming atau game.", 0, 0, 0, 0, ts(1)),
        (12, 3, "PUT digunakan untuk mengganti representasi resource secara utuh, sedangkan PATCH digunakan untuk mengubah sebagian field. Untuk memperbarui profil, PATCH sering lebih fleksibel jika klien hanya mengirim field yang berubah, sementara PUT memerlukan representasi lengkap sesuai kontrak API.", 0, 0, 0, 0, ts(1)),
        (13, 3, "Periksa ketergantungan fungsional dan atribut berulang. 1NF menuntut nilai atomik, 2NF menghapus ketergantungan parsial pada kunci komposit, dan 3NF menghapus ketergantungan transitif. Normalisasi harus tetap mempertimbangkan kebutuhan query dan performa.", 0, 0, 0, 0, ts(1)),
        (14, 3, "Sequence diagram bermanfaat ketika urutan pengiriman pesan antar objek atau komponen perlu dijelaskan secara kronologis, terutama untuk skenario yang melibatkan beberapa boundary, controller, service, atau entitas.", 0, 0, 0, 0, ts(1)),
        (15, 3, "Hashing password bersifat satu arah dan setiap verifikasi dilakukan dengan membandingkan hasil hash setelah diberi salt. Encryption bersifat reversible dan memerlukan pengelolaan kunci; untuk password autentikasi sebaiknya memakai hashing kuat, bukan encryption.", 0, 0, 0, 0, ts(1)),
    ]
    conn.executemany(
        """
        INSERT INTO answers (question_id, user_id, answer_text, score, is_accepted, is_hidden, edited_by_admin, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        answers,
    )

    seed_votes = [
        (1, 1, "upvote", ts(69)),
        (2, 1, "upvote", ts(69)),
        (4, 1, "upvote", ts(68)),
        (5, 1, "upvote", ts(67)),
        (6, 1, "upvote", ts(66)),
        (1, 2, "upvote", ts(67)),
        (3, 2, "upvote", ts(66)),
        (1, 3, "upvote", ts(44)),
        (2, 3, "upvote", ts(43)),
        (3, 3, "upvote", ts(42)),
        (4, 3, "upvote", ts(41)),
        (1, 4, "upvote", ts(24)),
        (2, 4, "upvote", ts(23)),
        (3, 4, "upvote", ts(22)),
    ]
    conn.executemany(
        "INSERT INTO votes (user_id, answer_id, vote_type, created_at) VALUES (?, ?, ?, ?)",
        seed_votes,
    )

    conn.execute(
        """
        INSERT INTO reports (reporter_id, question_id, answer_id, reason, status, created_at)
        VALUES (2, 6, NULL, 'Spam / Promosi Joki Tugas Akademik', 'pending', ?)
        """,
        (ts(1),),
    )

    conn.commit()
