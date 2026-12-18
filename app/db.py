"""SQLite storage: schema, seed data and small helpers."""
import json
import os
import sqlite3
from datetime import datetime, timezone

DATA_DIR = os.environ.get("DATA_DIR", os.path.join(os.path.dirname(__file__), "..", "data"))
DB_PATH = os.path.join(DATA_DIR, "kids-health.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS kids (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,
    color      TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS trackers (
    id         INTEGER PRIMARY KEY,
    key        TEXT UNIQUE,              -- set for built-in trackers, NULL for custom ones
    name       TEXT NOT NULL,
    emoji      TEXT NOT NULL,
    fields     TEXT NOT NULL,            -- JSON list of field definitions
    hidden     INTEGER NOT NULL DEFAULT 0,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS medicines (
    id                 INTEGER PRIMARY KEY,
    name               TEXT NOT NULL,
    unit               TEXT NOT NULL,
    default_amount     REAL,
    min_interval_hours REAL,
    max_per_24h        INTEGER,
    hidden             INTEGER NOT NULL DEFAULT 0,
    created_at         TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS entries (
    id         INTEGER PRIMARY KEY,
    kid_id     INTEGER NOT NULL REFERENCES kids(id) ON DELETE CASCADE,
    tracker_id INTEGER NOT NULL REFERENCES trackers(id) ON DELETE CASCADE,
    ts         TEXT NOT NULL,            -- UTC, ISO 8601 with Z
    data       TEXT NOT NULL,            -- JSON {field_id: value}
    note       TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_entries_kid_ts ON entries(kid_id, ts);
CREATE INDEX IF NOT EXISTS idx_entries_tracker ON entries(tracker_id, kid_id, ts);
"""

BUILTIN_TRACKERS = [
    {
        "key": "temperature",
        "name": "Temperature",
        "emoji": "🌡️",
        "fields": [
            {"id": "temp", "label": "Temperature", "type": "number", "unit": "°C",
             "decimals": 1, "min": 34, "max": 43, "ref": 38, "primary": True},
            {"id": "method", "label": "Measured", "type": "choice",
             "options": ["Ear", "Forehead", "Rectal", "Armpit", "Mouth"]},
        ],
    },
    {
        "key": "medicine",
        "name": "Medicine",
        "emoji": "💊",
        "fields": [
            {"id": "medicine", "label": "Medicine", "type": "medicine", "locked": True},
            {"id": "dose", "label": "Amount", "type": "dose", "locked": True},
        ],
    },
    {
        "key": "poop",
        "name": "Poop",
        "emoji": "💩",
        "fields": [
            {"id": "consistency", "label": "Consistency", "type": "choice",
             "options": ["Hard", "Normal", "Soft", "Mushy", "Watery"], "primary": True},
            {"id": "color", "label": "Colour", "type": "choice",
             "options": ["Brown", "Yellow", "Green", "Black", "Red", "Pale", "Other"]},
            {"id": "amount", "label": "Amount", "type": "choice",
             "options": ["Small", "Normal", "Large"]},
            {"id": "where", "label": "Where", "type": "choice",
             "options": ["Nappy", "Potty / toilet"]},
        ],
    },
    {
        "key": "note",
        "name": "Note",
        "emoji": "📝",
        "fields": [
            {"id": "text", "label": "Note", "type": "text", "primary": True},
        ],
    },
]


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = connect()
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        existing = {r["key"] for r in conn.execute("SELECT key FROM trackers WHERE key IS NOT NULL")}
        order = conn.execute("SELECT COALESCE(MAX(sort_order), -1) FROM trackers").fetchone()[0]
        for t in BUILTIN_TRACKERS:
            if t["key"] in existing:
                continue
            order += 1
            conn.execute(
                "INSERT INTO trackers (key, name, emoji, fields, sort_order, created_at) VALUES (?,?,?,?,?,?)",
                (t["key"], t["name"], t["emoji"], json.dumps(t["fields"], ensure_ascii=False), order, now_iso()),
            )
        conn.commit()
    finally:
        conn.close()


def get_setting(conn, key, default=None):
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(conn, key, value):
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, str(value)),
    )


def delete_setting(conn, key):
    conn.execute("DELETE FROM settings WHERE key = ?", (key,))


def kid_row(r):
    return {"id": r["id"], "name": r["name"], "color": r["color"]}


def tracker_row(r):
    return {
        "id": r["id"], "key": r["key"], "name": r["name"], "emoji": r["emoji"],
        "fields": json.loads(r["fields"]), "hidden": bool(r["hidden"]), "sort_order": r["sort_order"],
    }


def medicine_row(r):
    return {
        "id": r["id"], "name": r["name"], "unit": r["unit"], "default_amount": r["default_amount"],
        "min_interval_hours": r["min_interval_hours"], "max_per_24h": r["max_per_24h"],
        "hidden": bool(r["hidden"]),
    }


def entry_row(r):
    return {
        "id": r["id"], "kid_id": r["kid_id"], "tracker_id": r["tracker_id"], "ts": r["ts"],
        "data": json.loads(r["data"]), "note": r["note"] or "", "revision": r["updated_at"],
    }
