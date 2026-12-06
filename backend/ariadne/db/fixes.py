"""One-off fixes, applied once per install at start-up (see migrate.py). Add new ones at the end.

Example:

    @fix("2027-01-10-close-duplicate-adverts")
    def _close_duplicates(s):
        ...
"""
from ariadne.db.migrate import fix  # noqa: F401
