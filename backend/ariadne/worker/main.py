"""Worker: runs each user's scheduled chain (inbox, discovery, outreach, portals, housekeeping).

Phase 0: a heartbeat only. The per user scheduler arrives in Phase 8.
"""
import logging
import time

log = logging.getLogger("worker")


def run(heartbeat_seconds: int = 300, iterations: int | None = None) -> None:
    n = 0
    while iterations is None or n < iterations:
        log.info("worker alive")
        n += 1
        if iterations is None or n < iterations:
            time.sleep(heartbeat_seconds)
