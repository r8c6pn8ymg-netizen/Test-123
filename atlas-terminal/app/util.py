"""Hilfsfunktionen: Retries, Marktzeiten, Rate-Limit."""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, time as dtime
from zoneinfo import ZoneInfo

log = logging.getLogger("atlas.util")

BERLIN = ZoneInfo("Europe/Berlin")
NEW_YORK = ZoneInfo("America/New_York")


def retry(fn, attempts: int = 3, base_delay: float = 2.0, what: str = "Abruf"):
    """Führt fn bis zu `attempts`-mal aus, mit exponentiellem Backoff (2 s, 4 s, ...)."""
    last = None
    for i in range(attempts):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 – jede Ausnahme zählt als Fehlversuch
            last = exc
            if i < attempts - 1:
                delay = base_delay * (2 ** i)
                log.warning("%s fehlgeschlagen (Versuch %d/%d): %s – neuer Versuch in %.0f s",
                            what, i + 1, attempts, exc, delay)
                time.sleep(delay)
    raise last  # type: ignore[misc]


def xetra_open(now: datetime | None = None) -> bool:
    now = (now or datetime.now(BERLIN)).astimezone(BERLIN)
    return now.weekday() < 5 and dtime(9, 0) <= now.time() <= dtime(17, 30)


def us_open(now: datetime | None = None) -> bool:
    now = (now or datetime.now(NEW_YORK)).astimezone(NEW_YORK)
    return now.weekday() < 5 and dtime(9, 30) <= now.time() <= dtime(16, 0)


def any_market_open(now: datetime | None = None) -> bool:
    return xetra_open(now) or us_open(now)


class RateLimiter:
    """Höchstens `rate` Aufrufe pro Sekunde (gleitendes Fenster), threadsicher."""

    def __init__(self, rate: int):
        self.rate = rate
        self._stamps: list[float] = []
        self._lock = threading.Lock()

    def wait(self) -> None:
        while True:
            with self._lock:
                now = time.monotonic()
                self._stamps = [s for s in self._stamps if now - s < 1.0]
                if len(self._stamps) < self.rate:
                    self._stamps.append(now)
                    return
                sleep_for = 1.0 - (now - self._stamps[0]) + 0.01
            time.sleep(max(sleep_for, 0.01))
