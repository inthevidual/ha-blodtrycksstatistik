"""SQLite store in the add-on's /data (included in Home Assistant backups)."""
import os
import sqlite3
import threading

DB_PATH = os.environ.get("BLODTRYCK_DB", "/data/blodtryck.sqlite3")

_lock = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS readings (
    id INTEGER PRIMARY KEY,
    device_id TEXT NOT NULL,
    device_name TEXT,
    device_time TEXT NOT NULL,      -- cuff's time, ISO UTC
    received_at TEXT NOT NULL,      -- when Home Assistant got it, ISO UTC
    clock_ok INTEGER NOT NULL,      -- 0: cuff clock not set, use received_at
    taken_at TEXT NOT NULL,         -- the time we show: device_time or received_at
    sys INTEGER NOT NULL,
    dia INTEGER NOT NULL,
    bpm INTEGER,
    irregular_pulse INTEGER,
    body_movement INTEGER,
    cuff_loose INTEGER,
    improper_position INTEGER,
    hidden INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    UNIQUE (device_id, device_time)
);
CREATE INDEX IF NOT EXISTS readings_taken ON readings (taken_at);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);
"""

COLUMNS = (
    "device_id",
    "device_name",
    "device_time",
    "received_at",
    "clock_ok",
    "taken_at",
    "sys",
    "dia",
    "bpm",
    "irregular_pulse",
    "body_movement",
    "cuff_loose",
    "improper_position",
)


def _connect():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init():
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    with _lock, _connect() as conn:
        conn.executescript(SCHEMA)


def insert_readings(readings):
    """Insert new readings; ones already stored are left untouched.

    Returns how many were new.
    """
    if not readings:
        return 0
    rows = []
    for r in readings:
        row = dict(r)
        row["taken_at"] = r["device_time"] if r["clock_ok"] else r["received_at"]
        rows.append(tuple(row.get(c) for c in COLUMNS))
    placeholders = ",".join("?" for _ in COLUMNS)
    with _lock, _connect() as conn:
        before = conn.total_changes
        conn.executemany(
            f"INSERT OR IGNORE INTO readings ({','.join(COLUMNS)}) VALUES ({placeholders})",
            rows,
        )
        return conn.total_changes - before


def readings(start_utc=None, end_utc=None, include_hidden=True):
    """Readings with start <= taken_at < end (ISO UTC strings), oldest first."""
    where, args = [], []
    if start_utc:
        where.append("taken_at >= ?")
        args.append(start_utc)
    if end_utc:
        where.append("taken_at < ?")
        args.append(end_utc)
    if not include_hidden:
        where.append("hidden = 0")
    sql = "SELECT * FROM readings"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY taken_at, id"
    with _lock, _connect() as conn:
        return [dict(r) for r in conn.execute(sql, args)]


def set_hidden(reading_id, hidden):
    with _lock, _connect() as conn:
        cur = conn.execute(
            "UPDATE readings SET hidden = ? WHERE id = ?", (int(bool(hidden)), reading_id)
        )
        if not cur.rowcount:
            return None
        row = conn.execute("SELECT * FROM readings WHERE id = ?", (reading_id,)).fetchone()
        return dict(row)


def stats():
    with _lock, _connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS total, SUM(hidden) AS hidden, "
            "MIN(taken_at) AS first, MAX(taken_at) AS last FROM readings"
        ).fetchone()
        return {
            "total": row["total"] or 0,
            "hidden": row["hidden"] or 0,
            "first": row["first"],
            "last": row["last"],
        }


def get_setting(key, default=None):
    with _lock, _connect() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default


def set_setting(key, value):
    with _lock, _connect() as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
