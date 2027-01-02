"""Approved ZIP update history stored inside the sealed workspace image."""

import json
import sqlite3

from .relational_history import new_id, utc_now

ZIP_HISTORY_TABLE = "zip_update_history"


def _ensure_history(db: sqlite3.Connection) -> None:
    db.execute(
        "CREATE TABLE IF NOT EXISTS zip_update_history ("
        "update_id TEXT PRIMARY KEY, backup_id TEXT NOT NULL, updated_at TEXT NOT NULL, "
        "old_version INTEGER NOT NULL, new_version INTEGER NOT NULL, added_ids TEXT NOT NULL)"
    )


def record_zip_update(db: sqlite3.Connection, backup_id: str, old_version: int,
                      new_version: int, added_ids: frozenset[str]) -> None:
    _ensure_history(db)
    db.execute("INSERT INTO zip_update_history VALUES (?, ?, ?, ?, ?, ?)",
               (new_id(), backup_id, utc_now().isoformat(), old_version, new_version,
                json.dumps(sorted(added_ids))))


def read_zip_history(db: sqlite3.Connection) -> list:
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                  (ZIP_HISTORY_TABLE,)).fetchone() is None:
        return []
    return db.execute(
        "SELECT update_id, backup_id, updated_at, old_version, new_version, added_ids "
        "FROM zip_update_history ORDER BY updated_at DESC, update_id"
    ).fetchall()


def restore_zip_history(source: sqlite3.Connection, target: sqlite3.Connection) -> None:
    rows = read_zip_history(source)
    if rows:
        _ensure_history(target)
        target.executemany("INSERT OR IGNORE INTO zip_update_history VALUES (?, ?, ?, ?, ?, ?)", rows)
