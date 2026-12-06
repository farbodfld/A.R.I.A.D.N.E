"""Encryption at rest for personal data: documents, OAuth tokens, API keys, bot tokens.

Fernet (AES 128 CBC + HMAC SHA256) through MultiFernet, so a new key can be added in front
and old data still decrypts until it is re-encrypted.
"""
import os
from functools import lru_cache
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from ariadne.core.config import Settings, get_settings

__all__ = ["Cipher", "InvalidToken", "generate_key", "get_cipher"]


def generate_key() -> str:
    return Fernet.generate_key().decode()


def _load_or_create_key_file(path: Path) -> str:
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    path.parent.mkdir(parents=True, exist_ok=True)
    key = generate_key()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(key + "\n")
    return key


class Cipher:
    def __init__(self, keys: list[str]):
        if not keys:
            raise ValueError("at least one encryption key is required")
        self._f = MultiFernet([Fernet(k.encode()) for k in keys])

    def encrypt(self, data: bytes) -> bytes:
        return self._f.encrypt(data)

    def decrypt(self, token: bytes) -> bytes:
        return self._f.decrypt(token)

    def encrypt_str(self, text: str) -> str:
        return self.encrypt(text.encode("utf-8")).decode("ascii")

    def decrypt_str(self, token: str) -> str:
        return self.decrypt(token.encode("ascii")).decode("utf-8")

    def rotate(self, token: bytes) -> bytes:
        """Re-encrypt with the newest key."""
        return self._f.rotate(token)


def cipher_from_settings(s: Settings) -> Cipher:
    keys = [k.strip() for k in s.secret_keys.split(",") if k.strip()]
    if not keys:
        keys = [_load_or_create_key_file(s.key_file)]
    return Cipher(keys)


@lru_cache
def get_cipher() -> Cipher:
    return cipher_from_settings(get_settings())
