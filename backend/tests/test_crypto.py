import stat

import pytest

from ariadne.core.config import Settings
from ariadne.core.crypto import Cipher, InvalidToken, cipher_from_settings, generate_key


def test_round_trip():
    c = Cipher([generate_key()])
    token = c.encrypt(b"transcript bytes")
    assert token != b"transcript bytes"
    assert c.decrypt(token) == b"transcript bytes"
    assert c.decrypt_str(c.encrypt_str("ya29.token")) == "ya29.token"


def test_wrong_key_fails():
    token = Cipher([generate_key()]).encrypt(b"x")
    with pytest.raises(InvalidToken):
        Cipher([generate_key()]).decrypt(token)


def test_rotation_keeps_old_data_readable():
    old, new = generate_key(), generate_key()
    token = Cipher([old]).encrypt(b"cv")
    rotated = Cipher([new, old])
    assert rotated.decrypt(token) == b"cv"
    assert Cipher([new]).decrypt(rotated.rotate(token)) == b"cv"


def test_key_file_created_once_and_private():
    s = Settings()
    c1 = cipher_from_settings(s)
    assert s.key_file.exists()
    if hasattr(stat, "S_IMODE"):
        assert stat.S_IMODE(s.key_file.stat().st_mode) & 0o077 == 0
    c2 = cipher_from_settings(s)
    assert c2.decrypt(c1.encrypt(b"same key")) == b"same key"


def test_env_keys_win_over_key_file(monkeypatch):
    key = generate_key()
    monkeypatch.setenv("ARIADNE_SECRET_KEYS", key)
    s = Settings()
    c = cipher_from_settings(s)
    assert not s.key_file.exists()
    assert Cipher([key]).decrypt(c.encrypt(b"a")) == b"a"
