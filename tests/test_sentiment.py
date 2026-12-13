"""Tests fuer den Reiter "Sentiment Overall" (makro_ml/sentiment.py): Perzentile nur aus der Vergangenheit,
kein Blick in die Zukunft, Verfuegbarkeitsverzoegerung, Konsens-Zaehlung und Zonen. Ohne Netz (synthetische Daten)."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "makro_ml"))
import sentiment as S  # noqa: E402


def test_past_pct_gegen_unabhaengige_rechnung():
    rng = np.random.default_rng(1)
    s = pd.Series(rng.normal(size=400).round(1), index=pd.date_range("2000-01-07", periods=400, freq="W-FRI"))
    p = S.past_pct(s, 52, 20)
    for i in [19, 20, 51, 52, 200, 399]:
        w = s.iloc[max(0, i - 51):i + 1].to_numpy()
        if len(w) < 20:
            assert np.isnan(p.iloc[i])
            continue
        x = w[-1]
        ref = 100 * ((w < x).sum() + 0.5 * ((w == x).sum() - 1)) / (len(w) - 1)
        assert p.iloc[i] == pytest.approx(ref)
    assert p.dropna().between(0, 100).all()


def test_past_pct_ohne_zukunft():
    """Werte nach dem Tag t veraendern das Perzentil am Tag t nicht."""
    rng = np.random.default_rng(2)
    s = pd.Series(rng.normal(size=300), index=pd.date_range("2005-01-07", periods=300, freq="W-FRI"))
    full = S.past_pct(s, 104, 52)
    cut = S.past_pct(s.iloc[:200], 104, 52)
    pd.testing.assert_series_equal(full.iloc[:200], cut)


def test_asof_beachtet_veroeffentlichung():
    weeks = pd.date_range("2020-01-03", periods=10, freq="W-FRI")
    s = pd.Series([1.0, 2.0], index=pd.to_datetime(["2020-01-31", "2020-02-29"]))
    avail = s.index + pd.offsets.MonthEnd(0) + pd.Timedelta(days=20)   # wie Margin Debt
    r = S.asof(s, avail, weeks)
    assert r[pd.Timestamp("2020-02-14")] != r[pd.Timestamp("2020-02-14")]   # NaN: Januar erst ab 20.02. bekannt
    assert r[pd.Timestamp("2020-02-21")] == 1.0
    assert r[pd.Timestamp("2020-03-06")] == 1.0                            # Februar erst ab 20.03.


def test_weekly_close_ohne_unfertige_woche():
    px = pd.Series([1.0, 2.0, 3.0], index=pd.to_datetime(["2026-12-03", "2026-12-04", "2026-12-07"]))
    w = S.weekly_close(px)
    assert list(w.index) == [pd.Timestamp("2026-12-04")]   # Woche bis 11.12. ist noch nicht fertig


def test_konsens_und_zonen():
    idx = pd.date_range("2020-01-03", periods=3, freq="W-FRI")
    pct = {"momentum": pd.Series([5, 50, 95], index=idx, dtype=float),
           "aaii": pd.Series([8, 50, 92], index=idx, dtype=float),
           "vix": pd.Series([30, np.nan, 90], index=idx, dtype=float),
           "gtrends": pd.Series([0, 0, 0], index=idx, dtype=float)}      # nur Anzeige: zaehlt nicht
    c = S.consensus(pct)
    assert list(c["buy_n"]) == [2, 0, 0] and list(c["sell_n"]) == [0, 0, 3]
    assert list(c["avail_n"]) == [3, 2, 3]
    assert c["score"].iloc[0] == pytest.approx((5 + 8 + 30) / 3)
    assert np.isnan(c["score"].iloc[1])                                  # weniger als 3 Quellen
    assert S.zone(20)[0] == "Extreme Angst" and S.zone(35)[1] == "kauf" and S.zone(35.1)[1] == "neutral"
    assert S.zone(65)[1] == "vorsicht" and S.zone(79.9)[0] == "Gier" and S.zone(80)[0] == "Extreme Gier"


def test_google_trends_unabhaengig_von_skalierung():
    """Google skaliert auf das Maximum des Abrufs (Zukunftswissen); die Perzentile aendern sich dadurch nicht."""
    rng = np.random.default_rng(3)
    d = pd.date_range("2021-12-12", periods=120, freq="W-SUN")
    g = pd.DataFrame({"date": d, "stock_market_crash": rng.integers(1, 60, 120), "recession": rng.integers(1, 60, 120),
                      "buy_stocks": rng.integers(1, 60, 120), "partial": 0})
    g2 = g.copy()
    for k in ("stock_market_crash", "recession", "buy_stocks"):
        g2[k] = g2[k] * 1.5
    pd.testing.assert_series_equal(S.gtrends_greed(g), S.gtrends_greed(g2))


def test_forward_returns():
    w = pd.Series([100.0, 110.0, 99.0], index=pd.date_range("2020-01-03", periods=3, freq="W-FRI"))
    r = S.fwd_returns(w, 1)
    assert r.iloc[0] == pytest.approx(10.0) and r.iloc[1] == pytest.approx(-10.0) and np.isnan(r.iloc[2])


def test_bofa_kassenquote_daten_und_richtung():
    """bofa_cash.csv: lueckenlos monatlich, plausible Werte, jede Zeile mit Quelle; viel Kasse = Angst (umgedreht)."""
    b = pd.read_csv(S.SEED / "bofa_cash.csv", parse_dates=["date"])
    assert (b["date"].dt.day == 1).all() and b["date"].is_unique
    full = pd.date_range(b["date"].min(), b["date"].max(), freq="MS")
    assert len(full) == len(b)                                            # keine Luecke
    assert b["bofa_cash"].between(2.5, 7.0).all()                         # Spanne der Umfrage seit 2001
    assert b["quelle"].fillna("").str.len().gt(5).all()
    cash = b.set_index("date")["bofa_cash"]
    pm = 100 - S.past_pct(cash, S.WIN_M, S.MIN_M)
    i = cash.idxmin()
    if not np.isnan(pm[i]):
        assert pm[i] >= 90                                                # Rekordtief bei Kasse = Gier
    meta = {s[0]: s for s in S.SOURCES}
    assert meta["bofa"][3] is False and "bofa" in S.MAX_ALTER            # nur Anzeige
