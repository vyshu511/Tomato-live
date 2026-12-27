"""Dispatch worker: consumes the Redis queue, and sweeps once a second for expiries and retries.
Run as its own process (`python worker.py`) or inside the web process with RUN_WORKER=true."""
import logging
import threading
import time

from app.db import init_db
from app.redis_client import QUEUE_KEY, r
from app.services import dispatch

log = logging.getLogger("tomato")


def run(stop: threading.Event) -> None:
    last_sweep = 0.0
    while not stop.is_set():
        try:
            job = r.brpop([QUEUE_KEY], timeout=1)
            if job:
                dispatch.dispatch_order(job[1])
            if time.monotonic() - last_sweep >= 1:
                dispatch.sweep()
                last_sweep = time.monotonic()
        except Exception:
            log.exception("worker loop error; retrying")
            stop.wait(2)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    init_db()
    log.info("dispatch worker started")
    run(threading.Event())
