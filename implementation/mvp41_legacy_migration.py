"""Copy a local synthetic legacy SQLite workspace into an empty sealed store."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3

from cryptography.exceptions import InvalidTag

from .memory_store import STORAGE_SCHEMA_VERSION
from .mvp41_encrypted_store import EncryptedMemoryStore
from .mvp41_transfer_encryption import NONCE_BYTES, SALT_BYTES, derive_passphrase_cipher

LEGACY_CONTEXT = b"mvp41-synthetic-store-v1"
TABLES = ("relational_events", "memory_records", "memory_uses", "memory_tombstones")


def _decrypt_legacy(cipher, sealed: bytes, context: bytes) -> bytes:
    if not isinstance(sealed, bytes) or len(sealed) < NONCE_BYTES + 16:
        raise ValueError("Invalid legacy encrypted value.")
    try:
        return cipher.decrypt(sealed[:NONCE_BYTES], sealed[NONCE_BYTES:], context)
    except InvalidTag as exc:
        raise ValueError("Could not unlock legacy memory.") from exc


def migrate_legacy_synthetic_store(source: Path, target: EncryptedMemoryStore,
                                   relationship_id: str, passphrase: str) -> dict[str, int]:
    """Copy one complete relationship without writing to the source."""
    if source.resolve() == target.path.resolve():
        raise ValueError("Source and destination must be different.")
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as old:
        old.row_factory = sqlite3.Row
        old.execute("PRAGMA trusted_schema=OFF")
        old.execute("PRAGMA query_only=ON")
        old.execute("BEGIN")
        if old.execute("PRAGMA user_version").fetchone()[0] != STORAGE_SCHEMA_VERSION:
            raise ValueError("Unsupported legacy schema.")
        tables = {row[0] for row in old.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        expected = {"relationships", *TABLES}
        if tables not in (expected, expected | {"mvp41_key_check"}):
            raise ValueError("Unexpected legacy tables.")
        relationships = old.execute("SELECT * FROM relationships").fetchall()
        if len(relationships) != 1 or relationships[0]["relationship_id"] != relationship_id:
            raise ValueError("Unrecognized synthetic workspace.")
        if old.execute("PRAGMA quick_check").fetchone()[0] != "ok" or old.execute(
            "PRAGMA foreign_key_check"
        ).fetchone() is not None:
            raise ValueError("Invalid legacy database.")
        cipher = None
        if "mvp41_key_check" in tables:
            key = old.execute("SELECT salt, sealed FROM mvp41_key_check WHERE id=1").fetchone()
            if key is None or not isinstance(key["salt"], bytes) or len(key["salt"]) != SALT_BYTES:
                raise ValueError("Invalid legacy key record.")
            cipher = derive_passphrase_cipher(passphrase, key["salt"])
            if _decrypt_legacy(cipher, key["sealed"], LEGACY_CONTEXT) != b"mvp41-key-check":
                raise ValueError("Invalid legacy key check.")

        with target._transaction() as new:
            if new.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='legacy_migration'"
            ).fetchone() or any(new.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone() for table in TABLES):
                raise ValueError("The sealed workspace already contains history or a migration.")
            new.execute("PRAGMA defer_foreign_keys=ON")
            new.execute("DELETE FROM relationships WHERE relationship_id=?", (relationship_id,))
            new.execute("INSERT INTO relationships VALUES (?, ?, ?, ?)", tuple(relationships[0]))
            counts = {}
            for table in TABLES:
                columns = [row["name"] for row in new.execute(f"PRAGMA table_info({table})")]
                projection = ", ".join(columns)
                placeholders = ", ".join("?" for _ in columns)
                count = 0
                for old_row in old.execute(f"SELECT {projection} FROM {table} WHERE relationship_id=?",
                                           (relationship_id,)):
                    row = dict(old_row)
                    if table == "memory_records":
                        if cipher is not None:
                            binding = [row["relationship_id"], row["memory_id"], row["version"]]
                            context = LEGACY_CONTEXT + json.dumps(binding).encode("utf-8")
                            row["content"] = _decrypt_legacy(cipher, row["content"], context).decode("utf-8")
                        target._record(row)
                    new.execute(f"INSERT INTO {table} ({projection}) VALUES ({placeholders})",
                                tuple(row[column] for column in columns))
                    count += 1
                counts[table] = count
            new.execute("CREATE TABLE legacy_migration (completed INTEGER NOT NULL CHECK(completed=1))")
            new.execute("INSERT INTO legacy_migration VALUES (1)")
    return counts
