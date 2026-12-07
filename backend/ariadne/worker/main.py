"""Worker: carries out users' runs (queued from the web app, or by the daily schedule).

Every POLL seconds: queue each user's daily chain once their morning time has passed (in their own timezone:
inbox, searches, outreach, portals, housekeeping) and their inbox checks, then carry out queued runs one at a
time. A failed step of the chain halts the rest of that day's chain until the user resumes it. Portal browser
runs (option A) are left to the portal service.
"""
import logging
import time

from ariadne.discovery import runs

log = logging.getLogger("worker")
POLL = 30


def tick() -> int:
    runs.schedule_due()
    return runs.work_queue()


def run(poll_seconds: int = POLL, iterations: int | None = None) -> None:
    n = runs.recover_interrupted()
    if n:
        log.warning("%d run(s) interrupted by the last stop were marked failed", n)
    i = 0
    while iterations is None or i < iterations:
        try:
            done = tick()
            if done:
                log.info("carried out %d run(s)", done)
        except Exception:
            log.exception("worker tick failed")
        i += 1
        if iterations is None or i < iterations:
            time.sleep(poll_seconds)
