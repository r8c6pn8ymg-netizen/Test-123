"""Laden und Ergänzen von config.yaml."""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path

import yaml

log = logging.getLogger("atlas.config")

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = BASE_DIR / "config.yaml"
GENERIC_SEC_EMAIL = "atlas-terminal-user@example.com"
VALID_REGIONS = {"US", "DE"}
VALID_TYPES = {"Aktie", "ETF", "Index"}

_lock = threading.Lock()


@dataclass
class Ticker:
    symbol: str
    name: str
    region: str
    type: str

    def as_dict(self) -> dict:
        return {"symbol": self.symbol, "name": self.name, "region": self.region, "type": self.type}


@dataclass
class Config:
    sec_contact_email: str
    sec_email_is_placeholder: bool
    host: str
    port: int
    open_browser: bool
    database: Path
    prices_minutes: int
    news_minutes: int
    daily_time: str
    price_history_period: str
    sentiment_model: str
    default_watchlist: list[str]
    tickers: list[Ticker] = field(default_factory=list)

    def ticker(self, symbol: str) -> Ticker | None:
        s = symbol.upper()
        for t in self.tickers:
            if t.symbol.upper() == s:
                return t
        return None

    @property
    def symbols(self) -> list[str]:
        return [t.symbol for t in self.tickers]


def load_config(path: Path = CONFIG_PATH) -> Config:
    with _lock:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    email = str(raw.get("sec_contact_email") or "").strip()
    placeholder = False
    if not email:
        placeholder = True
        email = GENERIC_SEC_EMAIL
        log.warning(
            "Keine Kontakt-E-Mail für die SEC in config.yaml (sec_contact_email) eingetragen – "
            "verwende generischen Platzhalter %s. Bitte eigene Adresse eintragen.", email)
    server = raw.get("server") or {}
    sched = raw.get("schedule") or {}
    tickers = []
    for item in raw.get("tickers") or []:
        try:
            t = Ticker(symbol=str(item["symbol"]).strip(), name=str(item.get("name") or item["symbol"]),
                       region=str(item.get("region") or "US").upper(), type=str(item.get("type") or "Aktie"))
        except (KeyError, TypeError):
            log.warning("Ungültiger Ticker-Eintrag in config.yaml ignoriert: %r", item)
            continue
        if t.region not in VALID_REGIONS:
            t.region = "US"
        if t.type not in VALID_TYPES:
            t.type = "Aktie"
        tickers.append(t)
    db = Path(raw.get("database") or "atlas.db")
    if not db.is_absolute():
        db = path.parent / db
    return Config(
        sec_contact_email=email,
        sec_email_is_placeholder=placeholder,
        host=str(server.get("host", "127.0.0.1")),
        port=int(server.get("port", 8000)),
        open_browser=bool(server.get("open_browser", True)),
        database=db,
        prices_minutes=int(sched.get("prices_minutes", 15)),
        news_minutes=int(sched.get("news_minutes", 30)),
        daily_time=str(sched.get("daily_time", "06:30")),
        price_history_period=str(raw.get("price_history_period", "5y")),
        sentiment_model=str(raw.get("sentiment_model", "ProsusAI/finbert")),
        default_watchlist=[str(s) for s in (raw.get("default_watchlist") or [])],
        tickers=tickers,
    )


def _yaml_scalar(value: str) -> str:
    """Wert so ausgeben, dass er in einer YAML-Flow-Map sicher ist."""
    return yaml.safe_dump(value, default_flow_style=True, allow_unicode=True).strip().removesuffix("...").strip()


def append_ticker(t: Ticker, path: Path = CONFIG_PATH) -> None:
    """Hängt einen Ticker an die Liste 'tickers' an, ohne die Kommentare der Datei zu zerstören."""
    line = (f"  - {{symbol: {_yaml_scalar(t.symbol)}, name: {_yaml_scalar(t.name)}, "
            f"region: {t.region}, type: {t.type}}}\n")
    with _lock:
        text = path.read_text(encoding="utf-8")
        if not text.endswith("\n"):
            text += "\n"
        new_text = text + line
        parsed = yaml.safe_load(new_text)  # Kontrolle: Datei muss gültig bleiben
        if not any(str(i.get("symbol")) == t.symbol for i in parsed.get("tickers") or []):
            raise RuntimeError("config.yaml konnte nicht sicher ergänzt werden")
        path.write_text(new_text, encoding="utf-8")
