"""Versioned, authenticated encryption for local synthetic transfer files."""

import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

MAGIC = b"MVP41ENC\x01"
SALT_BYTES = 16
NONCE_BYTES = 12
TAG_BYTES = 16
MAX_PAYLOAD_BYTES = 1024 * 1024
HEADER_BYTES = len(MAGIC) + SALT_BYTES + NONCE_BYTES


def derive_passphrase_cipher(passphrase: str, salt: bytes) -> AESGCM:
    secret = passphrase.encode("utf-8")
    if not passphrase.strip() or len(secret) > 1024:
        raise ValueError("Enter a nonempty passphrase of at most 1024 UTF-8 bytes.")
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=600_000)
    return AESGCM(kdf.derive(secret))


def encrypt_transfer(payload: bytes, passphrase: str) -> bytes:
    if len(payload) > MAX_PAYLOAD_BYTES:
        raise ValueError("Transfer exceeds 1 MiB.")
    salt, nonce = os.urandom(SALT_BYTES), os.urandom(NONCE_BYTES)
    header = MAGIC + salt + nonce
    return header + derive_passphrase_cipher(passphrase, salt).encrypt(nonce, payload, header)


def decrypt_transfer(blob: bytes, passphrase: str) -> bytes:
    if (not HEADER_BYTES + TAG_BYTES <= len(blob) <= HEADER_BYTES + TAG_BYTES + MAX_PAYLOAD_BYTES
            or not blob.startswith(MAGIC)):
        raise ValueError("Invalid encrypted transfer.")
    header = blob[:HEADER_BYTES]
    salt = header[len(MAGIC):len(MAGIC) + SALT_BYTES]
    nonce = header[-NONCE_BYTES:]
    try:
        return derive_passphrase_cipher(passphrase, salt).decrypt(nonce, blob[HEADER_BYTES:], header)
    except InvalidTag as exc:
        raise ValueError("The encrypted transfer could not be authenticated.") from exc
