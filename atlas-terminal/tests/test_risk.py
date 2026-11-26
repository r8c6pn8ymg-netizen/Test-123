"""Kennzahlen gegen kleine, von Hand gerechnete Beispiele.

Konstruktion: Kurse P_t = 100 * exp(kumulierte Summe der Renditen). Dadurch sind die
Log-Renditen ln(P_t/P_{t-1}) exakt die vorgegebenen Zahlen und die Handrechnung bleibt einfach.

    r = [0,02; −0,01; 0,03; −0,02; 0,01]   (6 Kurse -> 5 Renditen)
"""
import math

import numpy as np
import pandas as pd
import pytest

from app import risk

R = [0.02, -0.01, 0.03, -0.02, 0.01]
RB = [0.01, -0.01, 0.01, -0.01, 0.00]
DATES = pd.date_range("2026-01-05", periods=6, freq="B")


def prices_from(returns, start=100.0, dates=DATES):
    cum = np.concatenate([[0.0], np.cumsum(returns)])
    return pd.Series(start * np.exp(cum), index=dates[: len(cum)])


def test_log_returns():
    # ln(P_t / P_{t-1}) gibt die Konstruktionsrenditen zurück: [0,02; −0,01; 0,03; −0,02; 0,01]
    r = risk.log_returns(prices_from(R))
    assert r.tolist() == pytest.approx(R, abs=1e-12)
    # Einfaches Beispiel: 100 -> 110 ergibt ln(1,1) = 0,0953102
    assert risk.log_returns(pd.Series([100.0, 110.0])).iloc[0] == pytest.approx(0.0953102, abs=1e-7)


def test_annualized_return():
    # Mittelwert = (0,02 − 0,01 + 0,03 − 0,02 + 0,01) / 5 = 0,03 / 5 = 0,006
    # annualisiert = 0,006 * 252 = 1,512
    assert risk.annualized_return(pd.Series(R)) == pytest.approx(1.512, abs=1e-12)


def test_annualized_volatility():
    # Abweichungen vom Mittel 0,006: 0,014; −0,016; 0,024; −0,026; 0,004
    # Quadrate: 0,000196 + 0,000256 + 0,000576 + 0,000676 + 0,000016 = 0,00172
    # Varianz (ddof=1) = 0,00172 / 4 = 0,00043 ; Std = √0,00043 = 0,0207364
    # annualisiert = 0,0207364 * √252 (15,8745) = 0,329181
    assert risk.annualized_volatility(pd.Series(R)) == pytest.approx(0.329181, abs=1e-6)


def test_sharpe_ratio():
    # (1,512 − 0,04) / 0,329181 = 1,472 / 0,329181 = 4,47171
    assert risk.sharpe_ratio(pd.Series(R), 0.04) == pytest.approx(4.47171, abs=1e-4)


def test_beta_with_inner_join():
    # Benchmark-Renditen RB = [0,01; −0,01; 0,01; −0,01; 0], Mittel 0
    # cov = (0,014*0,01 + 0,016*0,01 + 0,024*0,01 + 0,026*0,01 + 0) / 4 = 0,0008 / 4 = 0,0002
    # var(RB) = (4 * 0,0001) / 4 = 0,0001  ->  Beta = 0,0002 / 0,0001 = 2,0
    asset = prices_from(R)
    bench = prices_from(RB)
    # Benchmark hat einen zusätzlichen Handelstag, der beim Inner Join wegfallen muss
    extra = pd.Series([123.0], index=[pd.Timestamp("2026-01-03")])
    bench_extra = pd.concat([extra, bench]).sort_index()
    assert risk.beta(asset, bench_extra) == pytest.approx(2.0, abs=1e-9)


def test_beta_join_drops_non_common_days():
    # Titel ohne den 3. Kurs: gemeinsame Tage sind nur 5 -> Renditen werden auf den
    # angeglichenen Reihen gebildet (nicht auf den Originalreihen)
    asset = prices_from(R).drop(DATES[2])
    bench = prices_from(R)
    # identische Kurse auf gemeinsamen Tagen -> Beta exakt 1
    assert risk.beta(asset, bench) == pytest.approx(1.0, abs=1e-12)


def test_max_drawdown():
    # Kumulierte Log-Renditen: 0; 0,02; 0,01; 0,04; 0,02; 0,03
    # Hoch bei 0,04, Tief danach bei 0,02 -> Rückgang = e^(−0,02) − 1 = −0,0198013
    assert risk.max_drawdown(prices_from(R)) == pytest.approx(-0.0198013, abs=1e-7)
    # Einfach: 100, 120, 90, 130 -> (90 − 120) / 120 = −0,25
    assert risk.max_drawdown(pd.Series([100.0, 120.0, 90.0, 130.0])) == pytest.approx(-0.25)


def test_historical_var():
    # Sortiert: −0,02; −0,01; 0,01; 0,02; 0,03. Position (n−1)*0,05 = 0,2
    # lineare Interpolation: −0,02 + 0,2 * (−0,01 − (−0,02)) = −0,018
    assert risk.historical_var(pd.Series(R)) == pytest.approx(-0.018, abs=1e-12)


def test_correlation_matrix():
    # corr = cov / (std_a * std_b) = 0,0002 / (√0,00043 * √0,0001) = 0,0002 / 0,000207364 = 0,964486
    m = risk.correlation_matrix({"A": prices_from(R), "B": prices_from(RB)})
    assert m.loc["A", "B"] == pytest.approx(0.964486, abs=1e-6)
    assert m.loc["A", "A"] == pytest.approx(1.0)
    # Gegenläufige Reihe -> −1
    m2 = risk.correlation_matrix({"A": prices_from(R), "C": prices_from([-x for x in R])})
    assert m2.loc["A", "C"] == pytest.approx(-1.0)


def test_window_uses_last_252_returns():
    n = 300
    r = [0.001 * ((i % 7) - 3) for i in range(n)]
    p = prices_from(r, dates=pd.date_range("2024-01-01", periods=n + 1, freq="B"))
    w = risk.last_window(p)
    assert len(risk.log_returns(w)) == 252
    m = risk.metrics_for(p, None, None, 0.0)
    assert m["n_returns"] == 252
    assert m["volatility"] == pytest.approx(np.std(r[-252:], ddof=1) * math.sqrt(252))
