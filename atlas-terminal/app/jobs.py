"""Datenjobs, APScheduler und Initial-Load."""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from . import progress
from .config import Config, Ticker, load_config
from .db import Database
from .sentiment import update_sentiment
from .sources import edgar, fred, news, prices, yf_fundamentals
from .util import BERLIN, any_market_open

log = logging.getLogger("atlas.jobs")


class Jobs:
    def __init__(self, cfg: Config, db: Database):
        self.cfg = cfg
        self.db = db
        self.scheduler: BackgroundScheduler | None = None
        self._job_lock = threading.Lock()
        self.initial_done = threading.Event()

    def reload_config(self) -> None:
        self.cfg = load_config()

    # ---------------------------------------------------------------- Jobs
    def job_prices(self, force: bool = False, show_progress: bool = False, tickers: list[Ticker] | None = None):
        if not force and not any_market_open():
            log.info("Kursjob übersprungen: keine relevante Börse geöffnet")
            return
        prices.update_prices(self.db, tickers or self.cfg.tickers, period="5d", show_progress=show_progress)

    def job_news(self, show_progress: bool = False, tickers: list[Ticker] | None = None):
        news.update_news(self.db, tickers or self.cfg.tickers, show_progress=show_progress)
        update_sentiment(self.db, self.cfg.sentiment_model, show_progress=show_progress)

    def job_daily(self, show_progress: bool = False, tickers: list[Ticker] | None = None, with_fred: bool = True):
        if with_fred:
            fred.update_fred(self.db, show_progress=show_progress)
        self.job_fundamentals(show_progress=show_progress, tickers=tickers)

    def job_fundamentals(self, show_progress: bool = False, tickers: list[Ticker] | None = None):
        ts = tickers or self.cfg.tickers
        stocks = [t for t in ts if t.type == "Aktie"]
        for t in ts:
            if t.type != "Aktie":
                self.db.set_status("fundamentals", t.symbol, True, f"nicht anwendbar ({t.type})", "–")
        us = [t for t in stocks if t.region == "US"]
        de = [t for t in stocks if t.region == "DE"]
        if show_progress:
            progress.start_phase("fundamentals", "Lade Fundamentaldaten", len(stocks))
        edgar.update_us(self.db, us, self.cfg.sec_contact_email, show_progress=show_progress)
        yf_fundamentals.update_de(self.db, de, show_progress=show_progress, offset=len(us))
        self.db.set_status("fundamentals", "*", True, f"{len(stocks)} Aktien verarbeitet",
                           "SEC EDGAR (US) / Yahoo Finance (DE)")
        if show_progress:
            progress.end_phase("fundamentals")

    # ---------------------------------------------------------------- Initial-Load
    def _stale(self, source: str, hours: float) -> bool:
        st = self.db.get_status(source, "*")
        if not st or not st.get("updated_at"):
            return True
        ts = datetime.fromisoformat(st["updated_at"])
        return datetime.now(timezone.utc) - ts > timedelta(hours=hours)

    def initial_load(self) -> None:
        with self._job_lock:
            progress.set_active(True)
            try:
                self.db.kv_set("initial_load", {"running": True})
                # Kurse immer einmal beim Start (auch bei geschlossener Börse: letzter Schlusskurs)
                prices.update_prices(self.db, self.cfg.tickers, period="5d", show_progress=True)
                if self._stale("fred", 20):
                    fred.update_fred(self.db, show_progress=True)
                if self._stale("news", 0.5):
                    news.update_news(self.db, self.cfg.tickers, show_progress=True)
                if self._stale("fundamentals", 20):
                    self.job_fundamentals(show_progress=True)
                # Ab hier dürfen die regulären Jobs laufen – ein langsamer Modell-Download blockiert nichts.
                self.initial_done.set()
                update_sentiment(self.db, self.cfg.sentiment_model, show_progress=True)
            except Exception:  # noqa: BLE001
                log.exception("Initial-Load mit Fehler abgebrochen")
            finally:
                self.db.kv_set("initial_load", {"running": False,
                                                "finished_at": datetime.now(timezone.utc).isoformat()})
                progress.set_active(False)
                self.initial_done.set()

    def _guarded(self, fn, *args, **kwargs):
        def run():
            if not self.initial_done.is_set():
                return  # Initial-Load läuft noch
            try:
                fn(*args, **kwargs)
            except Exception:  # noqa: BLE001
                log.exception("Job %s fehlgeschlagen", getattr(fn, "__name__", fn))
        return run

    def start(self, run_initial: bool = True) -> None:
        hh, mm = (int(x) for x in self.cfg.daily_time.split(":"))
        sch = BackgroundScheduler(timezone=BERLIN, job_defaults={"coalesce": True, "max_instances": 1,
                                                                 "misfire_grace_time": 600})
        sch.add_job(self._guarded(self.job_prices), IntervalTrigger(minutes=self.cfg.prices_minutes),
                    id="prices", name="Kurse")
        sch.add_job(self._guarded(self.job_news), IntervalTrigger(minutes=self.cfg.news_minutes),
                    id="news", name="News + Sentiment")
        sch.add_job(self._guarded(self.job_daily), CronTrigger(hour=hh, minute=mm, timezone=BERLIN),
                    id="daily", name="Fundamentaldaten + FRED")
        sch.start()
        self.scheduler = sch
        if run_initial:
            threading.Thread(target=self.initial_load, name="initial-load", daemon=True).start()
        else:
            self.initial_done.set()

    def stop(self) -> None:
        if self.scheduler:
            self.scheduler.shutdown(wait=False)

    def fetch_new_ticker(self, t: Ticker) -> None:
        """Nach ADD: sofort Kurse, Fundamentaldaten und News für den neuen Ticker."""
        def run():
            try:
                prices.update_prices(self.db, [t], period="5y")
                self.job_fundamentals(tickers=[t])
                news.update_news(self.db, [t])
                update_sentiment(self.db, self.cfg.sentiment_model)
            except Exception:  # noqa: BLE001
                log.exception("Abruf für neuen Ticker %s fehlgeschlagen", t.symbol)
        threading.Thread(target=run, name=f"add-{t.symbol}", daemon=True).start()
