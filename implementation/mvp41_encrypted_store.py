"""Encrypt synthetic SQLite memory text without changing the governance schema."""

import json
import os
from pathlib import Path
import sqlite3

from cryptography.exceptions import InvalidTag

from .memory_store import MemoryStore
from .mvp41_transfer_encryption import NONCE_BYTES, SALT_BYTES, derive_passphrase_cipher

STORE_CONTEXT = b"mvp41-synthetic-store-v1"
KEY_CHECK = b"mvp41-key-check"


class EncryptedMemoryStore(MemoryStore):
    def __init__(self, path: Path, passphrase: str) -> None:
        if not passphrase.strip() or len(passphrase.encode("utf-8")) > 1024:
            raise ValueError("Enter a valid storage passphrase.")
        super().__init__(path)
        with self._transaction() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS mvp41_key_check "
                "(id INTEGER PRIMARY KEY CHECK(id=1), salt BLOB NOT NULL, sealed BLOB NOT NULL)"
            )
            check = db.execute("SELECT salt, sealed FROM mvp41_key_check WHERE id=1").fetchone()
            if check is None:
                if db.execute("SELECT 1 FROM relationships LIMIT 1").fetchone():
                    raise ValueError("Cannot initialize encryption on an existing unverified store.")
                salt = os.urandom(SALT_BYTES)
                self._cipher = derive_passphrase_cipher(passphrase, salt)
                db.execute("INSERT INTO mvp41_key_check VALUES (1, ?, ?)",
                           (salt, self._seal(KEY_CHECK, STORE_CONTEXT)))
            else:
                self._cipher = derive_passphrase_cipher(passphrase, check["salt"])
                if self._open(check["sealed"], STORE_CONTEXT) != KEY_CHECK:
                    raise ValueError("Storage key check failed.")

    def _seal(self, payload: bytes, context: bytes) -> bytes:
        nonce = os.urandom(NONCE_BYTES)
        return nonce + self._cipher.encrypt(nonce, payload, context)

    def _open(self, payload: bytes, context: bytes) -> bytes:
        if not isinstance(payload, bytes) or len(payload) < NONCE_BYTES + 16:
            raise ValueError("Invalid encrypted storage value.")
        try:
            return self._cipher.decrypt(payload[:NONCE_BYTES], payload[NONCE_BYTES:], context)
        except InvalidTag as exc:
            raise ValueError("The encrypted storage value could not be authenticated.") from exc

    @staticmethod
    def _row_context(relationship_id: str, memory_id: str, version: int) -> bytes:
        return STORE_CONTEXT + json.dumps([relationship_id, memory_id, version]).encode("utf-8")

    def _encode_content(self, content: str, relationship_id: str, memory_id: str,
                        version: int) -> bytes:
        return self._seal(content.encode("utf-8"), self._row_context(relationship_id, memory_id, version))

    def _decode_content(self, row: sqlite3.Row | dict) -> str:
        context = self._row_context(row["relationship_id"], row["memory_id"], row["version"])
        return self._open(row["content"], context).decode("utf-8")
