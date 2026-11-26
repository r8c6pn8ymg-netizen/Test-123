"""SQLite-Zugriff. Eine Datei, kein Setup."""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS prices (
    symbol TEXT NOT NULL, date TEXT NOT NULL,
    open REAL, high REAL, low REAL, close REAL, volume REAL,
    PRIMARY KEY (symbol, date)
);
CREATE TABLE IF NOT EXISTS ticker_meta (
    symbol TEXT PRIMARY KEY, currency TEXT, exchange TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS macro (
    series TEXT NOT NULL, date TEXT NOT NULL, value REAL,
    PRIMARY KEY (series, date)
);
CREATE TABLE IF NOT EXISTS news (
    id TEXT PRIMARY KEY, symbol TEXT NOT NULL, lang TEXT NOT NULL,
    title TEXT NOT NULL, publisher TEXT, published TEXT, link TEXT, source TEXT,
    fetched_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_news_symbol ON news(symbol, lang, published);
CREATE TABLE IF NOT EXISTS sentiment_cache (
    title_hash TEXT PRIMARY KEY, title TEXT, label TEXT, confidence REAL,
    p_pos REAL, p_neu REAL, p_neg REAL, model TEXT, scored_at TEXT
);
CREATE TABLE IF NOT EXISTS fundamentals (
    symbol TEXT NOT NULL, period_end TEXT NOT NULL, period_start TEXT,
    label TEXT, revenue REAL, net_income REAL, eps_diluted REAL,
    gross_margin REAL, net_margin REAL, computed TEXT, source TEXT,
    PRIMARY KEY (symbol, period_end)
);
CREATE TABLE IF NOT EXISTS filings (
    symbol TEXT NOT NULL, accession TEXT NOT NULL, form TEXT, filing_date TEXT,
    report_date TEXT, description TEXT, url TEXT,
    PRIMARY KEY (symbol, accession)
);
CREATE TABLE IF NOT EXISTS fetch_status (
    source TEXT NOT NULL, key TEXT NOT NULL, ok INTEGER, message TEXT,
    origin TEXT, updated_at TEXT,
    PRIMARY KEY (source, key)
);
CREATE TABLE IF NOT EXISTS kv (
    k TEXT PRIMARY KEY, v TEXT
);
"""


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._local = threading.local()
        self._write_lock = threading.Lock()
        with self.connect() as c:
            c.executescript(SCHEMA)

    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            self._local.conn = conn
        return conn

    @contextmanager
    def connect(self):
        conn = self._conn()
        with self._write_lock:
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise

    def query(self, sql: str, params: tuple | list = ()) -> list[dict]:
        cur = self._conn().execute(sql, params)
        return [dict(r) for r in cur.fetchall()]

    def query_one(self, sql: str, params: tuple | list = ()) -> dict | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    # ---- Status / Fortschritt -------------------------------------------------
    def set_status(self, source: str, key: str, ok: bool, message: str = "", origin: str = "") -> None:
        with self.connect() as c:
            c.execute(
                "INSERT INTO fetch_status(source,key,ok,message,origin,updated_at) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(source,key) DO UPDATE SET ok=excluded.ok, message=excluded.message, "
                "origin=excluded.origin, updated_at=excluded.updated_at",
                (source, key, 1 if ok else 0, message, origin, utcnow()))

    def get_status(self, source: str, key: str = "*") -> dict | None:
        return self.query_one("SELECT * FROM fetch_status WHERE source=? AND key=?", (source, key))

    def statuses(self, source: str) -> dict[str, dict]:
        return {r["key"]: r for r in self.query("SELECT * FROM fetch_status WHERE source=?", (source,))}

    def kv_set(self, k: str, v) -> None:
        with self.connect() as c:
            c.execute("INSERT INTO kv(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                      (k, json.dumps(v)))

    def kv_get(self, k: str, default=None):
        row = self.query_one("SELECT v FROM kv WHERE k=?", (k,))
        return json.loads(row["v"]) if row else default
