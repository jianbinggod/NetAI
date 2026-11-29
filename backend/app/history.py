import sqlite3
import time
from pathlib import Path

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "history.db"


def _conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts REAL NOT NULL,
            device_id TEXT,
            device_name TEXT,
            kind TEXT,
            title TEXT,
            detail TEXT,
            ok INTEGER
        )
        """
    )
    conn.commit()
    return conn


def add(device_id: str, device_name: str, kind: str, title: str, detail: str = "", ok: bool = True) -> int:
    conn = _conn()
    try:
        cur = conn.execute(
            "INSERT INTO events (ts, device_id, device_name, kind, title, detail, ok) VALUES (?,?,?,?,?,?,?)",
            (time.time(), device_id, device_name, kind, title, detail, 1 if ok else 0),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def list_events(device_id: str | None = None, limit: int = 100) -> list[dict]:
    conn = _conn()
    try:
        if device_id:
            rows = conn.execute(
                "SELECT * FROM events WHERE device_id = ? ORDER BY id DESC LIMIT ?",
                (device_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def clear(device_id: str | None = None) -> int:
    conn = _conn()
    try:
        if device_id:
            cur = conn.execute("DELETE FROM events WHERE device_id = ?", (device_id,))
        else:
            cur = conn.execute("DELETE FROM events")
        conn.commit()
        return cur.rowcount
    finally:
        conn.close()
