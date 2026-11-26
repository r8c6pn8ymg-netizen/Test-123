"""DE-Fundamentaldaten aus yfinance quarterly_income_stmt (Quelle: Yahoo Finance)."""
from __future__ import annotations

import logging
import math

import pandas as pd
import yfinance as yf

from .. import progress
from ..db import Database
from ..util import retry
from .edgar import store_fundamentals

log = logging.getLogger("atlas.yf_fa")
ORIGIN = "Yahoo Finance"


def _get(df: pd.DataFrame, row: str, col):
    if row not in df.index:
        return None
    v = df.at[row, col]
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f


def parse_income_stmt(df: pd.DataFrame, n_quarters: int = 8) -> list[dict]:
    rows = []
    if df is None or df.empty:
        return rows
    cols = sorted(df.columns, reverse=True)[:n_quarters]
    for col in cols:
        end = pd.Timestamp(col).strftime("%Y-%m-%d")
        rev = _get(df, "Total Revenue", col)
        ni = _get(df, "Net Income", col)
        eps = _get(df, "Diluted EPS", col)
        gp = _get(df, "Gross Profit", col)
        computed = []
        gm = None
        if rev:
            if gp is not None:
                gm = gp / rev
            else:
                cost = _get(df, "Cost Of Revenue", col)
                if cost is not None:
                    gm = (rev - cost) / rev
                    computed.append("Bruttomarge (Umsatz − Cost Of Revenue)")
        if all(v is None for v in (rev, ni, eps, gm)):
            continue
        q = (pd.Timestamp(col).month - 1) // 3 + 1
        rows.append({"period_start": None, "period_end": end, "label": f"Q{q} KJ{pd.Timestamp(col).year}",
                     "revenue": rev, "net_income": ni, "eps_diluted": eps, "gross_margin": gm,
                     "net_margin": (ni / rev) if (ni is not None and rev) else None, "computed": computed})
    return rows


def update_de(db: Database, tickers: list, show_progress: bool = False, offset: int = 0) -> dict:
    result = {}
    for i, t in enumerate(tickers, 1):
        try:
            df = retry(lambda: yf.Ticker(t.symbol).quarterly_income_stmt, attempts=3, what=f"FA {t.symbol}")
            rows = parse_income_stmt(df)
            if not rows:
                raise ValueError("Yahoo Finance liefert keine Quartalszahlen")
            store_fundamentals(db, t.symbol, rows, ORIGIN)
            db.set_status("fundamentals", t.symbol, True, f"{len(rows)} Quartale", ORIGIN)
            result[t.symbol] = None
        except Exception as exc:  # noqa: BLE001
            msg = f"{type(exc).__name__}: {exc}"
            log.error("FA %s: %s", t.symbol, msg)
            db.set_status("fundamentals", t.symbol, False, msg, ORIGIN)
            result[t.symbol] = msg
        if show_progress:
            progress.step(offset + i)
    return result
