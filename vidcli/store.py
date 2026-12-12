"""SQLite index and cache. Thumbnails are stored as files on disk."""

import hashlib
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS videos (
    video_key   TEXT PRIMARY KEY,
    url         TEXT,
    fingerprint TEXT,
    title       TEXT,
    ext         TEXT,
    format_id   TEXT,
    thumb_path  TEXT NOT NULL,
    thumb_sha   TEXT,
    source      TEXT,
    frame_time  REAL,
    duration    REAL,
    width       INTEGER,
    height      INTEGER,
    vcodec      TEXT,
    size        INTEGER,
    updated_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_videos_thumb_sha ON videos(thumb_sha);
CREATE INDEX IF NOT EXISTS idx_videos_url ON videos(url);

CREATE TABLE IF NOT EXISTS locations (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    video_key  TEXT NOT NULL REFERENCES videos(video_key) ON DELETE CASCADE,
    path       TEXT NOT NULL UNIQUE,
    last_seen  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_locations_key ON locations(video_key);
"""

NEW_COLUMNS = {
    "fingerprint": "TEXT",
    "title": "TEXT",
    "ext": "TEXT",
    "format_id": "TEXT",
}


def default_cache_dir():
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(
        os.path.expanduser("~"), ".cache"
    )
    return Path(base) / "vidcli"


def default_data_dir():
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(
        os.path.expanduser("~"), ".local", "share"
    )
    return Path(base) / "vidcli"


def _now():
    return datetime.now(timezone.utc).isoformat()


def safe_name(video_key):
    readable = re.sub(r"[^A-Za-z0-9_.-]", "_", video_key)[:80]
    digest = hashlib.sha1(video_key.encode("utf-8")).hexdigest()[:10]
    return f"{readable}-{digest}"


class Store:
    def __init__(self, cache_dir=None, data_dir=None):
        self.cache_dir = Path(cache_dir) if cache_dir else default_cache_dir()
        self.data_dir = Path(data_dir) if data_dir else default_data_dir()
        self.thumbs_dir = self.cache_dir / "thumbnails"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.thumbs_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / "index.sqlite3"
        self._migrate_legacy_db()
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript(SCHEMA)
        self._migrate()
        self.conn.commit()

    def _migrate_legacy_db(self):
        """Move an index left behind in the old cache location into the data dir."""
        legacy = default_cache_dir() / "index.sqlite3"
        if legacy == self.db_path or self.db_path.exists() or not legacy.is_file():
            return
        try:
            src = sqlite3.connect(str(legacy))
            try:
                dst = sqlite3.connect(str(self.db_path))
                try:
                    src.backup(dst)
                finally:
                    dst.close()
            finally:
                src.close()
        except sqlite3.Error:
            for suffix in ("", "-wal", "-shm"):
                try:
                    Path(str(self.db_path) + suffix).unlink()
                except OSError:
                    pass
            return
        for suffix in ("", "-wal", "-shm"):
            try:
                Path(str(legacy) + suffix).unlink()
            except OSError:
                pass

    def _migrate(self):
        cols = {row["name"] for row in self.conn.execute("PRAGMA table_info(videos)")}
        for name, decl in NEW_COLUMNS.items():
            if name not in cols:
                self.conn.execute(f"ALTER TABLE videos ADD COLUMN {name} {decl}")
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_videos_fingerprint ON videos(fingerprint)"
        )

    def close(self):
        self.conn.close()

    def thumb_path_for(self, video_key, fmt="jpeg"):
        ext = "webp" if fmt == "webp" else "jpg"
        return self.thumbs_dir / f"{safe_name(video_key)}.{ext}"

    # --- reads ------------------------------------------------------
    def get_video(self, video_key):
        row = self.conn.execute(
            "SELECT * FROM videos WHERE video_key=?", (video_key,)
        ).fetchone()
        return self._with_path(row)

    def get_by_url(self, url):
        row = self.conn.execute(
            "SELECT * FROM videos WHERE url=? ORDER BY updated_at DESC LIMIT 1", (url,)
        ).fetchone()
        return self._with_path(row)

    def get_by_thumb_sha(self, sha):
        row = self.conn.execute(
            "SELECT * FROM videos WHERE thumb_sha=? ORDER BY updated_at DESC LIMIT 1", (sha,)
        ).fetchone()
        return self._with_path(row)

    def get_by_fingerprint(self, fingerprint):
        row = self.conn.execute(
            "SELECT * FROM videos WHERE fingerprint=? ORDER BY updated_at DESC LIMIT 1",
            (fingerprint,),
        ).fetchone()
        return self._with_path(row)

    def primary_path(self, video_key):
        row = self.conn.execute(
            "SELECT path FROM locations WHERE video_key=? "
            "ORDER BY last_seen DESC, id DESC LIMIT 1",
            (video_key,),
        ).fetchone()
        return row["path"] if row else None

    def paths_for(self, video_key):
        rows = self.conn.execute(
            "SELECT path FROM locations WHERE video_key=? ORDER BY last_seen DESC", (video_key,)
        ).fetchall()
        return [r["path"] for r in rows]

    def all_videos(self):
        rows = self.conn.execute("SELECT * FROM videos ORDER BY updated_at DESC").fetchall()
        return [self._with_path(r) for r in rows]

    def all_locations(self):
        rows = self.conn.execute("SELECT * FROM locations ORDER BY last_seen DESC").fetchall()
        return [dict(r) for r in rows]

    # --- writes -----------------------------------------------------
    def upsert_video(self, video_key, *, url=None, fingerprint=None, title=None,
                     ext=None, format_id=None, thumb_path=None, thumb_sha=None,
                     source=None, frame_time=None, duration=None, width=None,
                     height=None, vcodec=None, size=None):
        now = _now()
        if self.get_video(video_key) is None:
            self.conn.execute(
                "INSERT INTO videos (video_key, url, fingerprint, title, ext, format_id, "
                "thumb_path, thumb_sha, source, frame_time, duration, width, height, "
                "vcodec, size, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (video_key, url, fingerprint, title, ext, format_id,
                 thumb_path or "", thumb_sha, source, frame_time,
                 duration, width, height, vcodec, size, now),
            )
        else:
            self.conn.execute(
                "UPDATE videos SET "
                "url=COALESCE(?,url), "
                "fingerprint=COALESCE(?,fingerprint), "
                "title=COALESCE(?,title), "
                "ext=COALESCE(?,ext), "
                "format_id=COALESCE(?,format_id), "
                "thumb_path=COALESCE(?,thumb_path), "
                "thumb_sha=COALESCE(?,thumb_sha), "
                "source=COALESCE(?,source), "
                "frame_time=COALESCE(?,frame_time), "
                "duration=COALESCE(?,duration), "
                "width=COALESCE(?,width), "
                "height=COALESCE(?,height), "
                "vcodec=COALESCE(?,vcodec), "
                "size=COALESCE(?,size), "
                "updated_at=? "
                "WHERE video_key=?",
                (url, fingerprint, title, ext, format_id, thumb_path, thumb_sha,
                 source, frame_time, duration, width, height, vcodec, size,
                 now, video_key),
            )
        self.conn.commit()

    def add_location(self, video_key, path):
        now = _now()
        self.conn.execute(
            "INSERT INTO locations (video_key, path, last_seen) VALUES (?,?,?) "
            "ON CONFLICT(path) DO UPDATE SET "
            "video_key=excluded.video_key, last_seen=excluded.last_seen",
            (video_key, str(path), now),
        )
        self.conn.commit()

    def remove_location(self, path):
        self.conn.execute("DELETE FROM locations WHERE path=?", (str(path),))
        self.conn.commit()

    def delete_video(self, video_key):
        self.conn.execute("DELETE FROM videos WHERE video_key=?", (video_key,))
        self.conn.commit()

    # --- internals --------------------------------------------------
    def _with_path(self, row):
        if row is None:
            return None
        rec = dict(row)
        rec["path"] = self.primary_path(rec["video_key"])
        return rec
