"""SQLite persistence for users, sessions, songs, and playlists."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
DB_PATH = DATA_DIR / "vocal_splits.db"

_local = threading.local()


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        _local.conn = conn
    return conn


@contextmanager
def db() -> Iterator[sqlite3.Connection]:
    conn = _connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def init_db() -> None:
    with db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                display_name TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS songs (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                job_id TEXT NOT NULL UNIQUE,
                title TEXT NOT NULL,
                mode TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'ready',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS playlists (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(user_id, name COLLATE NOCASE)
            );

            CREATE TABLE IF NOT EXISTS playlist_items (
                playlist_id TEXT NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
                song_id TEXT NOT NULL REFERENCES songs(id) ON DELETE CASCADE,
                position INTEGER NOT NULL DEFAULT 0,
                added_at TEXT NOT NULL,
                PRIMARY KEY (playlist_id, song_id)
            );

            CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
            CREATE INDEX IF NOT EXISTS idx_songs_user ON songs(user_id);
            CREATE INDEX IF NOT EXISTS idx_playlists_user ON playlists(user_id);
            """
        )


def create_user(email: str, password_hash: str, display_name: str) -> dict[str, Any]:
    user_id = uuid.uuid4().hex
    now = _utc_now()
    with db() as conn:
        conn.execute(
            "INSERT INTO users (id, email, password_hash, display_name, created_at) VALUES (?, ?, ?, ?, ?)",
            (user_id, email.strip().lower(), password_hash, display_name.strip(), now),
        )
        # Every new account starts with a default playlist
        playlist_id = uuid.uuid4().hex
        conn.execute(
            "INSERT INTO playlists (id, user_id, name, created_at) VALUES (?, ?, ?, ?)",
            (playlist_id, user_id, "My Songs", now),
        )
    return get_user_by_id(user_id)  # type: ignore[return-value]


def get_user_by_email(email: str) -> dict[str, Any] | None:
    with db() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE email = ?",
            (email.strip().lower(),),
        ).fetchone()
    return dict(row) if row else None


def get_user_by_id(user_id: str) -> dict[str, Any] | None:
    with db() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return dict(row) if row else None


def create_session(user_id: str, token: str, expires_at: str) -> None:
    with db() as conn:
        conn.execute(
            "INSERT INTO sessions (token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
            (token, user_id, _utc_now(), expires_at),
        )


def get_session(token: str) -> dict[str, Any] | None:
    with db() as conn:
        row = conn.execute(
            """
            SELECT s.token, s.user_id, s.expires_at, u.email, u.display_name
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token = ?
            """,
            (token,),
        ).fetchone()
    return dict(row) if row else None


def delete_session(token: str) -> None:
    with db() as conn:
        conn.execute("DELETE FROM sessions WHERE token = ?", (token,))


def delete_expired_sessions() -> None:
    with db() as conn:
        conn.execute("DELETE FROM sessions WHERE expires_at < ?", (_utc_now(),))


def upsert_song(
    *,
    user_id: str,
    job_id: str,
    title: str,
    mode: str,
    status: str = "ready",
) -> dict[str, Any]:
    now = _utc_now()
    with db() as conn:
        existing = conn.execute(
            "SELECT id FROM songs WHERE job_id = ?",
            (job_id,),
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE songs SET title = ?, mode = ?, status = ? WHERE job_id = ?",
                (title, mode, status, job_id),
            )
            song_id = existing["id"]
        else:
            song_id = uuid.uuid4().hex
            conn.execute(
                """
                INSERT INTO songs (id, user_id, job_id, title, mode, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (song_id, user_id, job_id, title, mode, status, now),
            )
            # Auto-add to default playlist
            playlist = conn.execute(
                "SELECT id FROM playlists WHERE user_id = ? ORDER BY created_at ASC LIMIT 1",
                (user_id,),
            ).fetchone()
            if playlist:
                max_pos = conn.execute(
                    "SELECT COALESCE(MAX(position), -1) AS m FROM playlist_items WHERE playlist_id = ?",
                    (playlist["id"],),
                ).fetchone()["m"]
                conn.execute(
                    """
                    INSERT OR IGNORE INTO playlist_items (playlist_id, song_id, position, added_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (playlist["id"], song_id, int(max_pos) + 1, now),
                )
    return get_song_by_job(job_id)  # type: ignore[return-value]


def get_song_by_job(job_id: str) -> dict[str, Any] | None:
    with db() as conn:
        row = conn.execute("SELECT * FROM songs WHERE job_id = ?", (job_id,)).fetchone()
    return dict(row) if row else None


def get_song(song_id: str) -> dict[str, Any] | None:
    with db() as conn:
        row = conn.execute("SELECT * FROM songs WHERE id = ?", (song_id,)).fetchone()
    return dict(row) if row else None


def list_songs(user_id: str) -> list[dict[str, Any]]:
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM songs WHERE user_id = ? ORDER BY created_at DESC",
            (user_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def delete_song(song_id: str, user_id: str) -> bool:
    with db() as conn:
        cur = conn.execute(
            "DELETE FROM songs WHERE id = ? AND user_id = ?",
            (song_id, user_id),
        )
    return cur.rowcount > 0


def create_playlist(user_id: str, name: str) -> dict[str, Any]:
    playlist_id = uuid.uuid4().hex
    now = _utc_now()
    with db() as conn:
        conn.execute(
            "INSERT INTO playlists (id, user_id, name, created_at) VALUES (?, ?, ?, ?)",
            (playlist_id, user_id, name.strip(), now),
        )
    return get_playlist(playlist_id)  # type: ignore[return-value]


def get_playlist(playlist_id: str) -> dict[str, Any] | None:
    with db() as conn:
        row = conn.execute("SELECT * FROM playlists WHERE id = ?", (playlist_id,)).fetchone()
    return dict(row) if row else None


def list_playlists(user_id: str) -> list[dict[str, Any]]:
    with db() as conn:
        rows = conn.execute(
            """
            SELECT p.*, COUNT(pi.song_id) AS song_count
            FROM playlists p
            LEFT JOIN playlist_items pi ON pi.playlist_id = p.id
            WHERE p.user_id = ?
            GROUP BY p.id
            ORDER BY p.created_at ASC
            """,
            (user_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def list_playlist_songs(playlist_id: str) -> list[dict[str, Any]]:
    with db() as conn:
        rows = conn.execute(
            """
            SELECT s.*, pi.position, pi.added_at
            FROM playlist_items pi
            JOIN songs s ON s.id = pi.song_id
            WHERE pi.playlist_id = ?
            ORDER BY pi.position ASC, pi.added_at ASC
            """,
            (playlist_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def add_song_to_playlist(playlist_id: str, song_id: str) -> None:
    with db() as conn:
        max_pos = conn.execute(
            "SELECT COALESCE(MAX(position), -1) AS m FROM playlist_items WHERE playlist_id = ?",
            (playlist_id,),
        ).fetchone()["m"]
        conn.execute(
            """
            INSERT OR IGNORE INTO playlist_items (playlist_id, song_id, position, added_at)
            VALUES (?, ?, ?, ?)
            """,
            (playlist_id, song_id, int(max_pos) + 1, _utc_now()),
        )


def remove_song_from_playlist(playlist_id: str, song_id: str) -> bool:
    with db() as conn:
        cur = conn.execute(
            "DELETE FROM playlist_items WHERE playlist_id = ? AND song_id = ?",
            (playlist_id, song_id),
        )
    return cur.rowcount > 0


def delete_playlist(playlist_id: str, user_id: str) -> bool:
    with db() as conn:
        # Keep at least one playlist per user
        count = conn.execute(
            "SELECT COUNT(*) AS c FROM playlists WHERE user_id = ?",
            (user_id,),
        ).fetchone()["c"]
        if count <= 1:
            return False
        cur = conn.execute(
            "DELETE FROM playlists WHERE id = ? AND user_id = ?",
            (playlist_id, user_id),
        )
    return cur.rowcount > 0


def rename_playlist(playlist_id: str, user_id: str, name: str) -> dict[str, Any] | None:
    with db() as conn:
        cur = conn.execute(
            "UPDATE playlists SET name = ? WHERE id = ? AND user_id = ?",
            (name.strip(), playlist_id, user_id),
        )
        if cur.rowcount == 0:
            return None
    return get_playlist(playlist_id)


def persist_job_meta(job_id: str, meta: dict[str, Any], output_dir: Path) -> None:
    """Write job metadata beside stems so restarts can rebuild the library."""
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / "meta.json"
    payload = {k: v for k, v in meta.items() if k not in {"source", "output_dir"}}
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def load_job_meta(output_dir: Path) -> dict[str, Any] | None:
    path = output_dir / "meta.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
