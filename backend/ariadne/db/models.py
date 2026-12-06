"""Database tables. Phase 0 has only the install-wide key/value table; user tables come in Phase 1."""
from typing import Any

from sqlalchemy import JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from ariadne.db.base import Base, TimestampMixin


class AppMeta(TimestampMixin, Base):
    """Install-wide settings and markers (e.g. one-off fixes already applied). Never user data."""
    __tablename__ = "app_meta"
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON, nullable=True)
