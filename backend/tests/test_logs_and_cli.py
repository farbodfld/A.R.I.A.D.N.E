import logging

from ariadne.cli import main
from ariadne.core.logs import RedactSecrets


def test_secrets_redacted():
    rec = logging.LogRecord("x", logging.INFO, "", 0, "key %s and bot %s",
                            ("sk-ant-api03-abcdefghijkl", "123456789:AAH" + "x" * 32), None)
    RedactSecrets().filter(rec)
    msg = rec.getMessage()
    assert "sk-ant" not in msg and "AAH" not in msg and msg.count("[redacted]") == 2


def test_gen_key(capsys):
    assert main(["gen-key"]) == 0
    assert len(capsys.readouterr().out.strip()) == 44


def test_migrate_command(capsys):
    assert main(["migrate"]) == 0
    assert "database up to date" in capsys.readouterr().out
