"""Tests für den Google-Trends-Baustein in research/update_data.py (ohne Netz)."""
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "research"))
import update_data as ud


def _write(tmp_path, n=80, partial_last=True, seed=0):
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2022-01-02", periods=n, freq="W-SUN")
    df = pd.DataFrame({"date": dates,
                       "stock_market_crash": rng.integers(3, 100, n),
                       "recession": rng.integers(3, 100, n),
                       "buy_stocks": rng.integers(3, 100, n),
                       "partial": 0})
    if partial_last:
        df.loc[n - 1, "partial"] = 1
    p = tmp_path / "gt.csv"
    df.to_csv(p, index=False)
    return p, df


def test_rolling_pct_uses_only_past():
    s = pd.Series([1.0, 2, 3, 4, 5])
    p = ud.rolling_pct(s, n=5, min_periods=3)
    assert np.isnan(p.iloc[1])
    assert p.iloc[2] == 100.0  # 3 > 1, 2


def test_partial_week_dropped_and_lagged(tmp_path):
    p, df = _write(tmp_path)
    g = ud.load_gtrends(str(p))
    # letzte vollständige Google-Woche (So) wird erst ab dem Montag 8 Tage später genutzt
    last_full = df.date.iloc[-2]
    assert g.index.max() == last_full + pd.Timedelta(days=8)
    assert g.dropna().between(0, 100).all()


def test_no_lookahead(tmp_path):
    p, df = _write(tmp_path)
    full = ud.load_gtrends(str(p))
    cut = df.iloc[:60].copy()
    cut["partial"] = 0
    pc = tmp_path / "cut.csv"
    cut.to_csv(pc, index=False)
    short = ud.load_gtrends(str(pc))
    common = short.dropna().index
    pd.testing.assert_series_equal(short.loc[common], full.loc[common])


def test_fear_terms_inverted(tmp_path):
    p, df = _write(tmp_path, partial_last=False)
    df.loc[df.index[-1], ["stock_market_crash", "recession"]] = 1000   # Angst-Spitze
    df.loc[df.index[-1], "buy_stocks"] = 0
    df.to_csv(p, index=False)
    assert ud.load_gtrends(str(p)).iloc[-1] == 0.0


def test_missing_file_gives_empty(tmp_path):
    assert ud.load_gtrends(str(tmp_path / "fehlt.csv")).empty


def test_trends_not_in_consensus():
    assert ud.GTRENDS_IN_CONSENSUS is False
