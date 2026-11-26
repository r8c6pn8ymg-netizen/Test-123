"""Kurse über yfinance (Batch-Download, auto_adjust=True)."""
from __future__ import annotations

import logging
import math

import pandas as pd
import yfinance as yf

from .. import progress
from ..db import Database, utcnow
from ..util import retry

log = logging.getLogger("atlas.prices")
ORIGIN = "Yahoo Finance (yfinance)"


def _currency_fallback(symbol: str, region: str) -> str:
    if symbol.upper().endswith("=X"):
        return symbol[3:6].upper() if len(symbol) >= 8 else "USD"
    if region == "DE" or symbol.upper().endswith(".DE") or symbol in ("^GDAXI", "^STOXX50E"):
        return "EUR"
    return "USD"


def download_batch(symbols: list[str], period: str) -> pd.DataFrame:
    def _do():
        df = yf.download(symbols, period=period, interval="1d", auto_adjust=True,
                         group_by="ticker", progress=False, threads=True)
        if df is None or df.empty:
            raise RuntimeError("yfinance lieferte keine Daten")
        return df
    return retry(_do, attempts=3, base_delay=2.0, what="yf.download")


def _frame_for(df: pd.DataFrame, symbol: str) -> pd.DataFrame | None:
    if isinstance(df.columns, pd.MultiIndex):
        lvl0 = df.columns.get_level_values(0)
        if symbol not in set(lvl0):
            return None
        sub = df[symbol]
    else:
        sub = df
    sub = sub.dropna(subset=["Close"])
    return sub if not sub.empty else None


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f


def store_frame(db: Database, symbol: str, sub: pd.DataFrame) -> int:
    rows = []
    for idx, r in sub.iterrows():
        d = pd.Timestamp(idx).strftime("%Y-%m-%d")
        rows.append((symbol, d, _num(r.get("Open")), _num(r.get("High")), _num(r.get("Low")),
                     _num(r.get("Close")), _num(r.get("Volume"))))
    with db.connect() as c:
        c.executemany(
            "INSERT INTO prices(symbol,date,open,high,low,close,volume) VALUES(?,?,?,?,?,?,?) "
            "ON CONFLICT(symbol,date) DO UPDATE SET open=excluded.open, high=excluded.high, "
            "low=excluded.low, close=excluded.close, volume=excluded.volume", rows)
    return len(rows)


def ensure_meta(db: Database, symbol: str, region: str) -> None:
    row = db.query_one("SELECT currency FROM ticker_meta WHERE symbol=?", (symbol,))
    if row and row["currency"]:
        return
    currency, exchange = None, None
    try:
        fi = yf.Ticker(symbol).fast_info
        currency = fi.get("currency")
        exchange = fi.get("exchange")
    except Exception as exc:  # noqa: BLE001
        log.info("Währung für %s nicht per fast_info abrufbar (%s) – Ableitung aus Region", symbol, exc)
    if not currency:
        currency = _currency_fallback(symbol, region)
    with db.connect() as c:
        c.execute("INSERT INTO ticker_meta(symbol,currency,exchange,updated_at) VALUES(?,?,?,?) "
                  "ON CONFLICT(symbol) DO UPDATE SET currency=excluded.currency, exchange=excluded.exchange, "
                  "updated_at=excluded.updated_at", (symbol, str(currency).upper(), exchange, utcnow()))


def update_prices(db: Database, tickers: list, period: str = "5d", show_progress: bool = False) -> dict:
    """Lädt alle Ticker in einem Batch und speichert sie. Gibt {symbol: fehler|None} zurück."""
    symbols = [t.symbol for t in tickers]
    result: dict[str, str | None] = {}
    total = len(symbols)
    if show_progress:
        progress.start_phase("prices", "Lade Kurse", total)
    # Symbole ohne Historie in der DB bekommen immer die volle Historie.
    have = {r["symbol"] for r in db.query("SELECT DISTINCT symbol FROM prices")}
    groups: dict[str, list[str]] = {}
    for s in symbols:
        groups.setdefault(period if s in have else "5y_full", []).append(s)
    done = 0
    for per, syms in groups.items():
        real_period = per if per != "5y_full" else "5y"
        try:
            df = download_batch(syms, real_period)
        except Exception as exc:  # noqa: BLE001
            msg = f"Kursabruf fehlgeschlagen: {exc}"
            log.error(msg)
            for s in syms:
                result[s] = msg
                db.set_status("prices", s, False, msg, ORIGIN)
                done += 1
                if show_progress:
                    progress.step(done)
            continue
        for s in syms:
            t = next(t for t in tickers if t.symbol == s)
            sub = _frame_for(df, s) if len(syms) > 1 or isinstance(df.columns, pd.MultiIndex) else df
            if sub is None or sub.empty:
                msg = "Keine Kursdaten von Yahoo Finance erhalten"
                result[s] = msg
                db.set_status("prices", s, False, msg, ORIGIN)
            else:
                n = store_frame(db, s, sub)
                ensure_meta(db, s, t.region)
                result[s] = None
                db.set_status("prices", s, True, f"{n} Tageskurse gespeichert", ORIGIN)
            done += 1
            if show_progress:
                progress.step(done)
    ok = sum(1 for v in result.values() if v is None)
    db.set_status("prices", "*", ok > 0, f"{ok}/{total} Ticker aktualisiert", ORIGIN)
    if show_progress:
        progress.end_phase("prices")
    return result
