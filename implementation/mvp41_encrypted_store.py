"""Persist an authenticated SQLite image while running memory queries in RAM."""

from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
from typing import Iterator

from cryptography.exceptions import InvalidTag

from .memory_store import MemoryStore
from .mvp41_transfer_encryption import NONCE_BYTES, SALT_BYTES, derive_passphrase_cipher

STORE_CONTEXT = b"mvp41-synthetic-sqlite-v2"


class EncryptedMemoryStore(MemoryStore):
    def __init__(self, path: Path, passphrase: str) -> None:
        if not passphrase.strip() or len(passphrase.encode("utf-8")) > 1024:
            raise ValueError("Enter a valid storage passphrase.")
        if not hasattr(sqlite3.Connection, "serialize") or not hasattr(sqlite3.Connection, "deserialize"):
            raise ValueError("This SQLite build does not support in-memory database images.")
        self._salt: bytes | None = None
        # Used only for deriving the in-session key during the first transaction.
        self._unlock_secret = passphrase
        try:
            super().__init__(path)
        finally:
            del self._unlock_secret

    def bind_windows_owner(self, sid: str) -> None:
        """Enroll on first successful unlock and reject a different account thereafter."""
        if not isinstance(sid, str) or not sid.startswith("S-1-") or len(sid) > 184:
            raise ValueError("Invalid Windows account identity.")
        with self._transaction() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS windows_owner (id INTEGER PRIMARY KEY CHECK(id=1), "
                "sid TEXT NOT NULL)"
            )
            owner = db.execute("SELECT sid FROM windows_owner WHERE id=1").fetchone()
            if owner is None:
                db.execute("INSERT INTO windows_owner VALUES (1, ?)", (sid,))
            elif owner["sid"] != sid:
                raise ValueError("This workspace belongs to another Windows account.")

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        disk = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        memory = sqlite3.connect(":memory:", isolation_level=None)
        try:
            disk.execute("BEGIN IMMEDIATE")
            tables = {row[0] for row in disk.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )}
            if tables and tables != {"encrypted_workspace"}:
                raise ValueError("This file is not an encrypted workspace.")
            if not tables:
                if self._salt is not None:
                    raise ValueError("The encrypted workspace is unavailable.")
                disk.execute(
                    "CREATE TABLE encrypted_workspace (id INTEGER PRIMARY KEY CHECK(id=1), "
                    "salt BLOB NOT NULL, sealed BLOB NOT NULL)"
                )
            row = disk.execute("SELECT salt, sealed FROM encrypted_workspace WHERE id=1").fetchone()
            if row is None and tables:
                raise ValueError("The encrypted database image is missing.")
            salt = row[0] if row else os.urandom(SALT_BYTES)
            if not isinstance(salt, bytes) or len(salt) != SALT_BYTES:
                raise ValueError("Invalid encrypted workspace salt.")
            if self._salt is None:
                self._cipher = derive_passphrase_cipher(self._unlock_secret, salt)
                self._salt = salt
            elif salt != self._salt:
                raise ValueError("The encrypted workspace changed. Unlock it again.")
            context = STORE_CONTEXT + salt
            if row:
                sealed = row[1]
                if not isinstance(sealed, bytes) or len(sealed) < NONCE_BYTES + 16:
                    raise ValueError("Invalid encrypted database image.")
                try:
                    image = self._cipher.decrypt(sealed[:NONCE_BYTES], sealed[NONCE_BYTES:], context)
                except InvalidTag as exc:
                    raise ValueError("The encrypted database image could not be authenticated.") from exc
                memory.deserialize(image)

            memory.row_factory = sqlite3.Row
            memory.execute("PRAGMA temp_store = MEMORY")
            memory.execute("PRAGMA foreign_keys = ON")
            memory.execute("PRAGMA secure_delete = ON")
            memory.execute("BEGIN IMMEDIATE")
            version = memory.execute("PRAGMA user_version").fetchone()[0]
            yield memory
            memory.commit()
            if not row or memory.total_changes or memory.execute("PRAGMA user_version").fetchone()[0] != version:
                nonce = os.urandom(NONCE_BYTES)
                sealed = nonce + self._cipher.encrypt(nonce, memory.serialize(), context)
                disk.execute("INSERT OR REPLACE INTO encrypted_workspace VALUES (1, ?, ?)", (salt, sealed))
            disk.commit()
        finally:
            memory.close()
            disk.close()
