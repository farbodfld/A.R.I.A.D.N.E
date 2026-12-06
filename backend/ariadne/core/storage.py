"""Document storage. Every blob is encrypted and lives under its owner's user id.

LocalEncryptedStore keeps files under data/blobs/<user_id>/. An S3 compatible store with the
same interface is added for the server profile later.
"""
import re
import uuid
from pathlib import Path
from typing import Protocol

from ariadne.core.crypto import Cipher

_KEY = re.compile(r"^[0-9a-f]{32}$")


class BlobStore(Protocol):
    def put(self, user_id: int, data: bytes) -> str: ...
    def get(self, user_id: int, key: str) -> bytes: ...
    def delete(self, user_id: int, key: str) -> None: ...
    def delete_user(self, user_id: int) -> int: ...


class LocalEncryptedStore:
    def __init__(self, root: Path, cipher: Cipher):
        self.root = Path(root)
        self.cipher = cipher

    def _path(self, user_id: int, key: str) -> Path:
        if not isinstance(user_id, int) or user_id <= 0:
            raise ValueError("invalid user id")
        if not _KEY.match(key):
            raise ValueError("invalid blob key")
        return self.root / str(user_id) / f"{key}.bin"

    def put(self, user_id: int, data: bytes) -> str:
        key = uuid.uuid4().hex
        path = self._path(user_id, key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(self.cipher.encrypt(data))
        return key

    def get(self, user_id: int, key: str) -> bytes:
        path = self._path(user_id, key)
        if not path.exists():
            raise FileNotFoundError(key)
        return self.cipher.decrypt(path.read_bytes())

    def delete(self, user_id: int, key: str) -> None:
        self._path(user_id, key).unlink(missing_ok=True)

    def delete_user(self, user_id: int) -> int:
        folder = self._path(user_id, "0" * 32).parent
        n = 0
        if folder.exists():
            for f in folder.glob("*.bin"):
                f.unlink()
                n += 1
            folder.rmdir()
        return n


def get_store() -> "LocalEncryptedStore":
    from ariadne.core.config import get_settings
    from ariadne.core.crypto import get_cipher
    return LocalEncryptedStore(get_settings().blobs_dir, get_cipher())
