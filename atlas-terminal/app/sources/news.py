"""Schlagzeilen aus yfinance (Ticker.news) und Google News RSS."""
from __future__ import annotations

import calendar
import hashlib
import logging
import re
import urllib.parse
from datetime import datetime, timezone

import feedparser
import requests
import yfinance as yf

from .. import progress
from ..db import Database, utcnow
from ..util import retry

log = logging.getLogger("atlas.news")
KEEP = 10
GOOGLE_EN = "https://news.google.com/rss/search?q={q}+stock&hl=en-US&gl=US&ceid=US:en"
GOOGLE_DE = "https://news.google.com/rss/search?q={q}+Aktie&hl=de&gl=DE&ceid=DE:de"


def norm_title(title: str) -> str:
    return re.sub(r"[^0-9a-zäöüß]+", " ", title.lower()).strip()


def title_hash(title: str) -> str:
    return hashlib.sha1(norm_title(title).encode("utf-8")).hexdigest()


def strip_publisher_suffix(title: str, publisher: str | None) -> str:
    """Entfernt das ' - Verlag'-Suffix, das Google News an Titel hängt."""
    t = (title or "").strip()
    if publisher:
        for sep in (" - ", " – ", " | "):
            suffix = f"{sep}{publisher}".strip()
            if t.endswith(suffix):
                return t[: -len(suffix)].rstrip(" -–|")
    if " - " in t:
        head, tail = t.rsplit(" - ", 1)
        if head and len(tail) <= 60:
            return head.strip()
    return t


def _iso(value) -> str | None:
    if value is None or value == "":
        return None
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(float(value), tz=timezone.utc).replace(microsecond=0).isoformat()
        s = str(value).strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()
    except (ValueError, OSError, OverflowError):
        return None


def _dig(d, *path):
    for p in path:
        if not isinstance(d, dict):
            return None
        d = d.get(p)
    return d


def parse_yahoo_item(item: dict) -> dict | None:
    """Robust gegen die verschiedenen Feldstrukturen von yfinance.news."""
    if not isinstance(item, dict):
        return None
    c = item.get("content") if isinstance(item.get("content"), dict) else item
    title = c.get("title") or item.get("title")
    if not title:
        return None
    publisher = (_dig(c, "provider", "displayName") or c.get("publisher") or item.get("publisher")
                 or (c.get("provider") if isinstance(c.get("provider"), str) else None))
    link = (_dig(c, "canonicalUrl", "url") or _dig(c, "clickThroughUrl", "url") or c.get("link")
            or item.get("link") or c.get("previewUrl") or (c.get("url") if isinstance(c.get("url"), str) else None))
    published = (_iso(c.get("pubDate")) or _iso(c.get("displayTime"))
                 or _iso(item.get("providerPublishTime")) or _iso(c.get("providerPublishTime")))
    return {"title": str(title).strip(), "publisher": publisher or "Yahoo Finance", "link": link,
            "published": published, "source": "Yahoo", "lang": "en"}


def fetch_yahoo(symbol: str) -> list[dict]:
    items = retry(lambda: yf.Ticker(symbol).news or [], attempts=3, what=f"Yahoo-News {symbol}")
    return [p for p in (parse_yahoo_item(i) for i in items) if p]


def parse_google_feed(text: str, lang: str) -> list[dict]:
    feed = feedparser.parse(text)
    out = []
    for e in feed.entries:
        publisher = _dig(e, "source", "title") if isinstance(e.get("source"), dict) else None
        title = strip_publisher_suffix(e.get("title", ""), publisher)
        if not title:
            continue
        published = None
        if e.get("published_parsed"):
            published = datetime.fromtimestamp(calendar.timegm(e.published_parsed), tz=timezone.utc).isoformat()
        out.append({"title": title, "publisher": publisher or "Google News", "link": e.get("link"),
                    "published": published, "source": "Google News", "lang": lang})
    return out


def fetch_google(name: str, lang: str) -> list[dict]:
    url = (GOOGLE_DE if lang == "de" else GOOGLE_EN).format(q=urllib.parse.quote_plus(name))

    def _do():
        r = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0 (AtlasTerminal)"})
        r.raise_for_status()
        return parse_google_feed(r.text, lang)
    return retry(_do, attempts=3, what=f"Google News {name} ({lang})")


def dedupe_newest(items: list[dict], keep: int = KEEP) -> list[dict]:
    seen, out = set(), []
    for it in sorted(items, key=lambda x: x.get("published") or "", reverse=True):
        h = norm_title(it["title"])
        if h in seen:
            continue
        seen.add(h)
        out.append(it)
    return out[:keep]


def update_news(db: Database, tickers: list, show_progress: bool = False) -> dict:
    result = {}
    if show_progress:
        progress.start_phase("news", "Lade News", len(tickers))
    for i, t in enumerate(tickers, 1):
        errors, collected = [], []
        try:
            collected += fetch_yahoo(t.symbol)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"Yahoo: {type(exc).__name__}: {exc}")
        try:
            collected += fetch_google(t.name, "en")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"Google News EN: {type(exc).__name__}: {exc}")
        if t.region == "DE":
            try:
                collected += fetch_google(t.name, "de")
            except Exception as exc:  # noqa: BLE001
                errors.append(f"Google News DE: {type(exc).__name__}: {exc}")
        now = utcnow()
        for lang in ("en", "de"):
            fresh = [c for c in collected if c["lang"] == lang]
            if not fresh:
                continue
            existing = db.query("SELECT title,publisher,published,link,source,lang FROM news "
                                "WHERE symbol=? AND lang=?", (t.symbol, lang))
            top = dedupe_newest(fresh + existing)
            with db.connect() as c:
                c.execute("DELETE FROM news WHERE symbol=? AND lang=?", (t.symbol, lang))
                c.executemany(
                    "INSERT OR IGNORE INTO news(id,symbol,lang,title,publisher,published,link,source,fetched_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?)",
                    [(f"{t.symbol}:{lang}:{title_hash(n['title'])}", t.symbol, lang, n["title"], n["publisher"],
                      n["published"], n["link"], n["source"], now) for n in top])
        ok = bool(collected)
        msg = "; ".join(errors) if errors else f"{len(collected)} Schlagzeilen abgerufen"
        if errors and collected:
            msg = f"{len(collected)} Schlagzeilen abgerufen; teilweise Fehler – {msg}"
        db.set_status("news", t.symbol, ok, msg, "Yahoo Finance + Google News RSS")
        result[t.symbol] = None if ok else msg
        if show_progress:
            progress.step(i)
    ok = sum(1 for v in result.values() if v is None)
    db.set_status("news", "*", ok > 0, f"{ok}/{len(tickers)} Ticker mit Schlagzeilen",
                  "Yahoo Finance + Google News RSS")
    if show_progress:
        progress.end_phase("news")
    return result
