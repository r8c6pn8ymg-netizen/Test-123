"""Abgleich mit echten Daten: letzter Kurs und 1J-Volatilität aus der DB gegen eine
unabhängige Neuberechnung aus frischen yfinance-Daten (Toleranz 0,5 %)."""
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yfinance as yf

from app.config import load_config
from app.db import Database
from app.sources import prices as price_source
from app import risk

ROOT = Path(__file__).resolve().parent.parent
REAL_DB = ROOT / "atlas.db"
SYMBOLS = ["AAPL", "SAP.DE"]
TOL = 0.005
REPORT = ROOT / "tests" / "abgleich_ergebnis.json"


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    if REAL_DB.exists():
        d = Database(REAL_DB)
        if all(d.query_one("SELECT COUNT(*) n FROM prices WHERE symbol=?", (s,))["n"] > 260 for s in SYMBOLS):
            return d
    d = Database(tmp_path_factory.mktemp("rd") / "rd.db")
    cfg = load_config()
    price_source.update_prices(d, [cfg.ticker(s) for s in SYMBOLS], period="5y")
    return d


def db_series(d, s):
    rows = d.query("SELECT date, close FROM prices WHERE symbol=? ORDER BY date", (s,))
    return pd.Series([r["close"] for r in rows], index=pd.to_datetime([r["date"] for r in rows]))


@pytest.mark.network
@pytest.mark.parametrize("symbol", SYMBOLS)
def test_last_price_and_volatility_match_fresh_yfinance(db, symbol):
    fresh = yf.Ticker(symbol).history(period="2y", interval="1d", auto_adjust=True)["Close"].dropna()
    assert len(fresh) > 260, "Zu wenig frische Daten von Yahoo"
    # Unabhängige Rechnung direkt mit numpy (nicht über app.risk)
    closes = fresh.values[-253:]
    lr = np.diff(np.log(closes))
    fresh_vol = float(np.std(lr, ddof=1) * math.sqrt(252))
    fresh_last = float(fresh.iloc[-1])

    s = db_series(db, symbol)
    db_last = float(s.iloc[-1])
    db_vol = risk.metrics_for(s, None, None, None)["volatility"]

    res = {"symbol": symbol, "db_last": db_last, "fresh_last": fresh_last,
           "last_dev_pct": (db_last / fresh_last - 1) * 100, "db_date": s.index[-1].strftime("%Y-%m-%d"),
           "fresh_date": fresh.index[-1].strftime("%Y-%m-%d"),
           "db_vol": db_vol, "fresh_vol": fresh_vol, "vol_dev_pct": (db_vol / fresh_vol - 1) * 100}
    data = json.loads(REPORT.read_text()) if REPORT.exists() else {}
    data[symbol] = res
    REPORT.write_text(json.dumps(data, indent=2))
    print(res)
    assert db_last == pytest.approx(fresh_last, rel=TOL)
    assert db_vol == pytest.approx(fresh_vol, rel=TOL)
