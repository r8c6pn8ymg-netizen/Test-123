"""FastAPI-App: liefert das Frontend und liest ausschließlich aus der SQLite-Datenbank."""
from __future__ import annotations

import logging
import math
import os
import re
from contextlib import asynccontextmanager
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import progress, risk
from .config import Ticker, append_ticker, load_config
from .db import Database
from .jobs import Jobs
from .sources.fred import SERIES as FRED_SERIES
from .sources.news import title_hash

log = logging.getLogger("atlas.api")
STATIC = Path(__file__).parent / "static"
OVERVIEW = ["SPY", "QQQ", "^GDAXI", "^STOXX50E", "URTH", "^VIX", "EURUSD=X"]
PRICE_ORIGIN = "Yahoo Finance (yfinance)"


class State:
    cfg = None
    db: Database | None = None
    jobs: Jobs | None = None


S = State()


def init_state() -> None:
    S.cfg = load_config()
    db_path = os.environ.get("ATLAS_DB") or S.cfg.database
    S.db = Database(Path(db_path))
    S.jobs = Jobs(S.cfg, S.db)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_state()
    if os.environ.get("ATLAS_NO_SCHEDULER") != "1":
        S.jobs.start(run_initial=True)
    else:
        S.jobs.initial_done.set()
    yield
    S.jobs.stop()


app = FastAPI(title="Atlas Terminal", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


# ------------------------------------------------------------------ Helfer
def clean(obj):
    """NaN/Inf -> None, numpy -> Python, damit immer gültiges JSON entsteht."""
    if isinstance(obj, dict):
        return {str(k): clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [clean(v) for v in obj]
    if isinstance(obj, (np.floating, float)):
        f = float(obj)
        return None if math.isnan(f) or math.isinf(f) else f
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, (pd.Timestamp, date)):
        return obj.isoformat()[:10]
    return obj


def J(obj) -> JSONResponse:
    return JSONResponse(clean(obj))


def status_of(source: str, key: str = "*") -> dict | None:
    st = S.db.get_status(source, key)
    if not st:
        return None
    return {"ok": bool(st["ok"]), "message": st["message"], "origin": st["origin"], "updated_at": st["updated_at"]}


def price_series(symbol: str, col: str = "close") -> pd.Series:
    rows = S.db.query(f"SELECT date, {col} AS v FROM prices WHERE symbol=? AND {col} IS NOT NULL ORDER BY date",
                      (symbol,))
    if not rows:
        return pd.Series(dtype=float)
    return pd.Series([r["v"] for r in rows], index=pd.to_datetime([r["date"] for r in rows]), name=symbol)


def currency_of(symbol: str) -> str | None:
    row = S.db.query_one("SELECT currency FROM ticker_meta WHERE symbol=?", (symbol,))
    return row["currency"] if row else None


def quote_row(symbol: str) -> dict:
    t = S.cfg.ticker(symbol)
    rows = S.db.query("SELECT date, close FROM prices WHERE symbol=? AND close IS NOT NULL ORDER BY date DESC LIMIT 2",
                      (symbol,))
    st = status_of("prices", symbol)
    base = {"symbol": symbol, "name": t.name if t else symbol, "type": t.type if t else None,
            "region": t.region if t else None, "currency": currency_of(symbol), "status": st}
    if not rows:
        base["error"] = (st or {}).get("message") or "Keine Kursdaten in der Datenbank"
        return base
    last = rows[0]["close"]
    prev = rows[1]["close"] if len(rows) > 1 else None
    base.update(last=last, date=rows[0]["date"], prev=prev,
                change=(last - prev) if prev else None, pct=((last / prev - 1) * 100) if prev else None)
    return base


def macro_series(sid: str) -> pd.Series:
    rows = S.db.query("SELECT date, value FROM macro WHERE series=? ORDER BY date", (sid,))
    if not rows:
        return pd.Series(dtype=float)
    return pd.Series([r["value"] for r in rows], index=pd.to_datetime([r["date"] for r in rows]), name=sid)


def macro_last(sid: str) -> dict:
    s = macro_series(sid)
    st = status_of("fred", sid)
    if s.empty:
        return {"series": sid, "value": None, "error": (st or {}).get("message") or "Keine Daten", "status": st}
    return {"series": sid, "value": float(s.iloc[-1]), "date": s.index[-1], "status": st}


def yoy(s: pd.Series) -> pd.Series:
    """Vorjahresveränderung in % für Monatsreihen (Wert / Wert vor 12 Monaten − 1)."""
    if s.empty:
        return s
    m = s.copy()
    m.index = m.index.to_period("M")
    m = m[~m.index.duplicated(keep="last")]
    prev = pd.Series(m.values, index=m.index + 12)  # Wert von vor 12 Monaten
    out = (m / prev.reindex(m.index) - 1.0) * 100
    out = out.dropna()
    out.index = out.index.to_timestamp()
    return out


def yoy_last(sid: str) -> dict:
    s = macro_series(sid)
    st = status_of("fred", sid)
    y = yoy(s)
    if y.empty:
        return {"series": sid, "value": None, "error": (st or {}).get("message") or "Keine Daten", "status": st}
    return {"series": sid, "value": float(y.iloc[-1]), "date": y.index[-1], "status": st}


def monthly(s: pd.Series, since: str = "2000-01-01") -> pd.Series:
    if s.empty:
        return s
    s = s[s.index >= since]
    return s.resample("MS").last().dropna()


def pair(a: pd.Series, b: pd.Series) -> dict:
    idx = sorted(set(a.index) | set(b.index))
    return {"dates": [d.strftime("%Y-%m-%d") for d in idx],
            "a": [None if d not in a.index else float(a[d]) for d in idx],
            "b": [None if d not in b.index else float(b[d]) for d in idx]}


# ------------------------------------------------------------------ Seiten
@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/status")
def api_status():
    sources = {}
    for src in ("prices", "fred", "news", "sentiment", "fundamentals"):
        sources[src] = status_of(src)
    il = S.db.kv_get("initial_load", {"running": False})
    has_prices = S.db.query_one("SELECT COUNT(*) AS n FROM prices")["n"] > 0
    return J({"progress": progress.snapshot(), "initial_load": il, "initial_done": S.jobs.initial_done.is_set(),
              "has_data": has_prices, "sources": sources,
              "sec_placeholder_email": S.cfg.sec_email_is_placeholder,
              "scheduler": [{"id": j.id, "name": j.name, "next_run": j.next_run_time.isoformat()
                             if j.next_run_time else None}
                            for j in (S.jobs.scheduler.get_jobs() if S.jobs.scheduler else [])]})


@app.get("/api/universe")
def api_universe():
    return J({"tickers": [dict(t.as_dict(), currency=currency_of(t.symbol)) for t in S.cfg.tickers],
              "default_watchlist": [s for s in S.cfg.default_watchlist if S.cfg.ticker(s)]})


def _symbols(param: str | None) -> list[str]:
    if not param:
        return [s for s in S.cfg.default_watchlist if S.cfg.ticker(s)]
    out = []
    for s in param.split(","):
        t = S.cfg.ticker(s.strip())
        if t and t.symbol not in out:
            out.append(t.symbol)
    return out


@app.get("/api/markets")
def api_markets(symbols: str | None = None):
    strip = {
        "ecb_rate": dict(macro_last("ECBDFR"), label="EZB-Einlagezins"),
        "fed_rate": dict(macro_last("DFF"), label="Fed Funds (eff.)"),
        "us10y": dict(macro_last("DGS10"), label="US 10J"),
        "bund10y": dict(macro_last("IRLTLT01DEM156N"), label="Bund 10J"),
        "cpi_us": dict(yoy_last("CPIAUCSL"), label="Inflation USA (ggü. Vorjahr)"),
        "hicp_ez": dict(yoy_last("CP0000EZ19M086NEST"), label="Inflation Eurozone (ggü. Vorjahr)"),
    }
    s10, s2 = macro_series("DGS10"), macro_series("DGS2")
    both = risk.align(s10.rename("a"), s2.rename("b"))
    if both.empty:
        strip["spread_2s10s"] = {"series": "DGS10-DGS2", "value": None, "label": "2s10s USA",
                                 "error": (status_of("fred", "DGS2") or {}).get("message") or "Keine Daten"}
    else:
        strip["spread_2s10s"] = {"series": "DGS10-DGS2", "label": "2s10s USA",
                                 "value": float(both["a"].iloc[-1] - both["b"].iloc[-1]), "date": both.index[-1]}
    return J({"overview": [quote_row(s) for s in OVERVIEW if S.cfg.ticker(s)],
              "watchlist": [quote_row(s) for s in _symbols(symbols)],
              "macro": strip, "prices_status": status_of("prices"), "fred_status": status_of("fred"),
              "price_origin": PRICE_ORIGIN})


RANGES = {"1M": 31, "6M": 183, "1J": 366, "5J": 5 * 366}


def perf_1y(s: pd.Series) -> dict | None:
    if s.empty:
        return None
    end = s.index[-1]
    past = s[s.index <= end - pd.Timedelta(days=365)]
    if past.empty:
        return None
    return {"from": past.index[-1], "to": end, "start": float(past.iloc[-1]), "end": float(s.iloc[-1]),
            "pct": (float(s.iloc[-1]) / float(past.iloc[-1]) - 1) * 100}


@app.get("/api/quote/{symbol}")
def api_quote(symbol: str, range: str = Query("1J")):
    t = S.cfg.ticker(symbol)
    if not t:
        raise HTTPException(404, f"{symbol} ist nicht im Universum. Mit 'ADD {symbol.upper()}' aufnehmen.")
    rows = S.db.query("SELECT date, open, high, low, close, volume FROM prices WHERE symbol=? ORDER BY date",
                      (t.symbol,))
    q = quote_row(t.symbol)
    if not rows:
        return J({"quote": q, "error": q.get("error"), "status": status_of("prices", t.symbol)})
    df = pd.DataFrame(rows)
    df["date"] = pd.to_datetime(df["date"])
    df = df.set_index("date")
    df["sma50"] = df["close"].rolling(50).mean()
    df["sma200"] = df["close"].rolling(200).mean()
    days = RANGES.get(range.upper(), 366)
    cut = df.index[-1] - pd.Timedelta(days=days)
    view = df[df.index >= cut]
    last_year = df[df.index >= df.index[-1] - pd.Timedelta(days=365)]
    hi = last_year["high"].max() if last_year["high"].notna().any() else last_year["close"].max()
    lo = last_year["low"].min() if last_year["low"].notna().any() else last_year["close"].min()
    mine = perf_1y(df["close"])
    bench = perf_1y(price_series("URTH"))
    vs = None
    if mine and bench:
        vs = {"title_pct": mine["pct"], "msci_pct": bench["pct"], "beat": mine["pct"] > bench["pct"],
              "diff_pp": mine["pct"] - bench["pct"], "from": mine["from"], "to": mine["to"],
              "currency_note": None if currency_of(t.symbol) in (None, "USD")
              else "Titel in Lokalwährung, MSCI World (URTH) in USD – Währungseffekt nicht bereinigt"}
    return J({"quote": q, "range": range.upper(),
              "series": {"dates": [d.strftime("%Y-%m-%d") for d in view.index],
                         "close": view["close"].tolist(), "volume": view["volume"].tolist(),
                         "sma50": view["sma50"].tolist(), "sma200": view["sma200"].tolist()},
              "high52": hi, "low52": lo, "vs_msci": vs,
              "vs_msci_error": None if vs else "Zu wenig Historie für den 1J-Vergleich oder URTH fehlt",
              "status": status_of("prices", t.symbol), "origin": PRICE_ORIGIN})


@app.get("/api/fa/{symbol}")
def api_fa(symbol: str):
    t = S.cfg.ticker(symbol)
    if not t:
        raise HTTPException(404, f"{symbol} ist nicht im Universum")
    if t.type != "Aktie":
        return J({"symbol": t.symbol, "name": t.name, "applicable": False,
                  "message": f"Fundamentaldaten nicht anwendbar ({t.type})"})
    rows = S.db.query("SELECT * FROM fundamentals WHERE symbol=? ORDER BY period_end DESC LIMIT 8", (t.symbol,))
    filings = S.db.query("SELECT form, filing_date, report_date, description, url FROM filings WHERE symbol=? "
                         "ORDER BY filing_date DESC", (t.symbol,)) if t.region == "US" else []
    st = status_of("fundamentals", t.symbol)
    for r in rows:
        r["computed"] = [c.strip() for c in (r.get("computed") or "").split(",") if c.strip()]
    return J({"symbol": t.symbol, "name": t.name, "region": t.region, "applicable": True,
              "currency": currency_of(t.symbol), "quarters": rows, "filings": filings,
              "source": rows[0]["source"] if rows else (st or {}).get("origin"),
              "cik": S.db.kv_get(f"cik:{t.symbol}"), "status": st,
              "error": None if rows else ((st or {}).get("message") or "Noch keine Fundamentaldaten geladen")})


def risk_free_for(currency: str | None) -> tuple[float | None, str]:
    if currency == "EUR":
        s = macro_series("ECBDFR")
        return (float(s.iloc[-1]) / 100 if not s.empty else None, "ECBDFR")
    s = macro_series("DGS3MO")
    return (float(s.iloc[-1]) / 100 if not s.empty else None,
            "DGS3MO" if currency in (None, "USD") else "DGS3MO (Ersatz für " + str(currency) + ")")


@app.get("/api/risk")
def api_risk(symbols: str | None = None):
    syms = _symbols(symbols)
    spy, urth = price_series("SPY"), price_series("URTH")
    out = []
    series = {}
    for s in syms:
        p = price_series(s)
        cur = currency_of(s)
        rf, rf_src = risk_free_for(cur)
        if len(p) < 3:
            out.append({"symbol": s, "error": (status_of("prices", s) or {}).get("message") or "Zu wenig Kursdaten"})
            continue
        m = risk.metrics_for(p, spy if len(spy) else None, urth if len(urth) else None, rf)
        m.update(symbol=s, currency=cur, risk_free=rf, risk_free_source=rf_src)
        out.append(m)
        series[s] = p
    corr = risk.correlation_matrix(series) if len(series) >= 2 else pd.DataFrame()
    return J({"metrics": out,
              "correlation": {"symbols": list(corr.columns), "matrix": corr.values.tolist()} if not corr.empty
              else None,
              "correlation_error": None if not corr.empty else "Mindestens zwei Ticker mit Kursdaten nötig",
              "window": risk.WINDOW, "status": status_of("prices"),
              "origin": PRICE_ORIGIN + "; risikoloser Zins: FRED DGS3MO (USD) / ECBDFR (EUR)"})


@app.get("/api/news")
def api_news(symbols: str | None = None, lang: str = "en"):
    lang = "de" if lang.lower() == "de" else "en"
    sent_st = status_of("sentiment")
    cache = {r["title_hash"]: r for r in S.db.query("SELECT * FROM sentiment_cache")}
    result = []
    for s in _symbols(symbols):
        t = S.cfg.ticker(s)
        rows = S.db.query("SELECT title, publisher, published, link, source, lang FROM news WHERE symbol=? "
                          "AND lang=? ORDER BY published DESC LIMIT 10", (s, lang))
        scores = []
        for r in rows:
            if lang == "de":
                r["sentiment"] = None
                r["sentiment_note"] = "kein Score (FinBERT versteht nur Englisch)"
                continue
            c = cache.get(title_hash(r["title"]))
            if c:
                r["sentiment"] = {"label": c["label"], "confidence": c["confidence"]}
                scores.append(c["p_pos"] - c["p_neg"])
            else:
                r["sentiment"] = None
                r["sentiment_note"] = ("Sentiment nicht verfügbar" if sent_st and not sent_st["ok"]
                                       else "noch nicht bewertet")
        avg = float(np.mean(scores)) if scores else None
        note = None
        if not rows:
            st = status_of("news", s)
            if lang == "de" and t.region != "DE":
                note = "Deutsche Schlagzeilen werden nur für DE-Ticker abgefragt"
            else:
                note = (st or {}).get("message") or "Noch keine Schlagzeilen geladen"
        result.append({"symbol": s, "name": t.name, "region": t.region, "items": rows,
                       "avg_sentiment": avg, "n_scored": len(scores), "note": note,
                       "status": status_of("news", s)})
    return J({"lang": lang, "tickers": result, "sentiment_status": sent_st, "status": status_of("news"),
              "origin": "Yahoo Finance (Ticker.news) + Google News RSS; Sentiment: FinBERT (lokal)"})


@app.get("/api/eco")
def api_eco():
    dff, ecb = macro_series("DFF"), macro_series("ECBDFR")
    cpi, hicp = macro_series("CPIAUCSL"), macro_series("CP0000EZ19M086NEST")
    unr, unr_de = macro_series("UNRATE"), macro_series("LRHUTTTTDEM156S")
    bund = macro_series("IRLTLT01DEM156N")
    curve = []
    for sid, label in (("DGS3MO", "3M"), ("DGS2", "2J"), ("DGS10", "10J")):
        m = macro_last(sid)
        curve.append({"tenor": label, "series": sid, "value": m.get("value"), "date": m.get("date"),
                      "error": m.get("error")})
    series_status = {sid: dict(status_of("fred", sid) or {"ok": False, "message": "noch nicht geladen"},
                               label=lbl) for sid, lbl in FRED_SERIES.items()}
    bund_m = monthly(bund, "1900-01-01")
    return J({"rates": pair(monthly(dff), monthly(ecb)),
              "inflation": pair(monthly(yoy(cpi)), monthly(yoy(hicp))),
              "unemployment": pair(monthly(unr), monthly(unr_de)),
              "curve": curve,
              "bund": {"dates": [d.strftime("%Y-%m-%d") for d in bund_m.index], "values": bund_m.tolist()},
              "series_status": series_status, "status": status_of("fred"), "origin": "FRED (St. Louis Fed), CSV"})


# ------------------------------------------------------------------ ADD
SYMBOL_RE = re.compile(r"^[A-Z0-9.^=\-]{1,20}$")
QUOTE_TYPES = {"EQUITY": "Aktie", "ETF": "ETF", "MUTUALFUND": "ETF", "INDEX": "Index", "CURRENCY": "Index",
               "CRYPTOCURRENCY": "Index", "FUTURE": "Index"}


class AddRequest(BaseModel):
    symbol: str


def validate_with_yfinance(symbol: str) -> Ticker:
    import yfinance as yf
    tk = yf.Ticker(symbol)
    hist = tk.history(period="1mo", auto_adjust=True)
    if hist is None or hist.empty:
        raise ValueError(f"Yahoo Finance kennt {symbol} nicht (keine Kurse)")
    info = {}
    try:
        info = tk.info or {}
    except Exception:  # noqa: BLE001
        info = {}
    name = info.get("shortName") or info.get("longName") or symbol
    name = re.sub(r",? (Inc\.?|Corporation|Corp\.?|AG|SE|plc|N\.V\.)$", "", name).strip() or symbol
    currency = (info.get("currency") or "").upper()
    region = "DE" if currency == "EUR" or symbol.endswith((".DE", ".F")) else "US"
    typ = QUOTE_TYPES.get(str(info.get("quoteType") or "").upper(), "Aktie")
    return Ticker(symbol=symbol, name=name, region=region, type=typ)


@app.post("/api/add")
def api_add(req: AddRequest):
    sym = req.symbol.strip().upper()
    if not SYMBOL_RE.match(sym):
        raise HTTPException(400, "Ungültiges Tickersymbol")
    if S.cfg.ticker(sym):
        return J({"ok": True, "added": False, "symbol": sym, "message": f"{sym} ist bereits im Universum"})
    try:
        t = validate_with_yfinance(sym)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"Ticker konnte nicht geprüft werden: {exc}") from exc
    append_ticker(t)
    S.cfg = load_config()
    S.jobs.cfg = S.cfg
    S.jobs.fetch_new_ticker(t)
    return J({"ok": True, "added": True, "symbol": sym, "ticker": t.as_dict(),
              "message": f"{sym} ({t.name}) aufgenommen – Daten werden geladen"})


@app.get("/api/help")
def api_help():
    return J({"commands": [
        {"cmd": "<TICKER>", "desc": "QUOTE für den Ticker öffnen, z. B. AAPL"},
        {"cmd": "<TICKER> FA", "desc": "Fundamentaldaten, z. B. SAP.DE FA"},
        {"cmd": "<TICKER> NEWS", "desc": "Schlagzeilen des Tickers"},
        {"cmd": "<TICKER> RISK", "desc": "Risikokennzahlen (Ticker wird zur Watchlist hinzugefügt)"},
        {"cmd": "MKTS / QUOTE / FA / RISK / NEWS / ECO", "desc": "Tab öffnen (auch F1–F6)"},
        {"cmd": "ADD <TICKER>", "desc": "Neuen Ticker prüfen, in config.yaml aufnehmen und Daten laden"},
        {"cmd": "WL <TICKER>", "desc": "Ticker zur Watchlist hinzufügen bzw. entfernen"},
        {"cmd": "HELP", "desc": "Diese Hilfe anzeigen"},
    ]})
