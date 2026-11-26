"""Risikokennzahlen – exakt nach Spezifikation (Tagesdaten, letzte 252 Handelstage)."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

WINDOW = 252
TRADING_DAYS = 252


def log_returns(prices: pd.Series) -> pd.Series:
    """r_t = ln(P_t / P_{t-1}) auf adjustierten Schlusskursen."""
    p = prices.dropna().astype(float)
    return np.log(p / p.shift(1)).dropna()


def last_window(prices: pd.Series, window: int = WINDOW) -> pd.Series:
    """Letzte `window` Renditen => die letzten window+1 Kurse."""
    return prices.dropna().iloc[-(window + 1):]


def annualized_volatility(r: pd.Series) -> float:
    return float(np.std(np.asarray(r, dtype=float), ddof=1) * math.sqrt(TRADING_DAYS))


def annualized_return(r: pd.Series) -> float:
    return float(np.mean(np.asarray(r, dtype=float)) * TRADING_DAYS)


def sharpe_ratio(r: pd.Series, risk_free: float) -> float:
    vol = annualized_volatility(r)
    return float((annualized_return(r) - risk_free) / vol) if vol > 0 else float("nan")


def align(*series: pd.Series) -> pd.DataFrame:
    """Inner Join der Datumsreihen."""
    return pd.concat(series, axis=1, join="inner").dropna()


def beta(asset_prices: pd.Series, bench_prices: pd.Series, window: int = WINDOW) -> float:
    """cov(r_Titel, r_Benchmark) / var(r_Benchmark); Datumsreihen vorher per Inner Join angeglichen."""
    df = align(asset_prices.rename("a"), bench_prices.rename("b")).iloc[-(window + 1):]
    ra, rb = log_returns(df["a"]), log_returns(df["b"])
    if len(ra) < 2:
        return float("nan")
    cov = np.cov(ra.values, rb.values, ddof=1)
    return float(cov[0, 1] / cov[1, 1]) if cov[1, 1] > 0 else float("nan")


def max_drawdown(prices: pd.Series) -> float:
    """Größter Rückgang vom Hoch zum Tief (negativ, z. B. -0,25 = -25 %)."""
    p = prices.dropna().astype(float)
    if p.empty:
        return float("nan")
    dd = p / p.cummax() - 1.0
    return float(dd.min())


def historical_var(r: pd.Series, level: float = 0.95) -> float:
    """Historischer VaR (1 Tag): (1-level)-Quantil der Log-Renditen (lineare Interpolation)."""
    return float(np.quantile(np.asarray(r, dtype=float), 1.0 - level))


def correlation_matrix(prices: dict[str, pd.Series], window: int = WINDOW) -> pd.DataFrame:
    """Korrelation der Tagesrenditen auf gemeinsamen Handelstagen."""
    if not prices:
        return pd.DataFrame()
    df = align(*[s.rename(k) for k, s in prices.items()]).iloc[-(window + 1):]
    rets = np.log(df / df.shift(1)).dropna()
    return rets.corr()


def metrics_for(prices: pd.Series, spy: pd.Series | None, urth: pd.Series | None, risk_free: float | None) -> dict:
    w = last_window(prices)
    r = log_returns(w)
    out = {"n_returns": int(len(r)), "start": w.index[0] if len(w) else None,
           "end": w.index[-1] if len(w) else None}
    if len(r) < 2:
        return out
    out["volatility"] = annualized_volatility(r)
    out["ann_return"] = annualized_return(r)
    out["sharpe"] = sharpe_ratio(r, risk_free) if risk_free is not None else None
    out["beta_spy"] = beta(prices, spy) if spy is not None and len(spy) else None
    out["beta_urth"] = beta(prices, urth) if urth is not None and len(urth) else None
    out["max_drawdown"] = max_drawdown(w)
    out["var95"] = historical_var(r)
    return out
