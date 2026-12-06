import pytest

from ariadne.core.crypto import Cipher, generate_key
from ariadne.core.storage import LocalEncryptedStore


@pytest.fixture
def store(tmp_path):
    return LocalEncryptedStore(tmp_path / "blobs", Cipher([generate_key()]))


def test_put_get_encrypted_on_disk(store, tmp_path):
    key = store.put(1, b"%PDF degree certificate")
    on_disk = (tmp_path / "blobs" / "1" / f"{key}.bin").read_bytes()
    assert b"degree certificate" not in on_disk
    assert store.get(1, key) == b"%PDF degree certificate"


def test_other_user_cannot_read(store):
    key = store.put(1, b"private")
    with pytest.raises(FileNotFoundError):
        store.get(2, key)


@pytest.mark.parametrize("bad", ["../1/abc", "x" * 32, "", "0" * 31])
def test_rejects_bad_keys(store, bad):
    with pytest.raises(ValueError):
        store.get(1, bad)


def test_rejects_bad_user(store):
    with pytest.raises(ValueError):
        store.put(0, b"x")


def test_delete_user_removes_everything(store, tmp_path):
    store.put(1, b"a"), store.put(1, b"b")
    keep = store.put(2, b"c")
    assert store.delete_user(1) == 2
    assert not (tmp_path / "blobs" / "1").exists()
    assert store.get(2, keep) == b"c"
