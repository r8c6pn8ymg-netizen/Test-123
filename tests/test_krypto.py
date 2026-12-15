"""Krypto-Konsens (makro_ml/krypto.py): kein Blick in die Zukunft, Trends-Verzoegerung, Konsens-Regel, Backtest ab t+1.
Synthetische Daten, kein Netz."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "makro_ml"))
import krypto  # noqa: E402


def _synth(n=1300, seed=3):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2019-01-01", periods=n, freq="D")
    r = rng.normal(0.001, 0.035, n) + np.sin(np.arange(n) / 90) * 0.004
    c = 5000 * np.exp(np.cumsum(r))
    px = pd.DataFrame({"Open": c, "High": c * (1 + rng.uniform(0, .03, n)), "Low": c * (1 - rng.uniform(0, .03, n)),
                       "Close": c, "Volume": rng.uniform(1e9, 3e9, n)}, index=idx)
    fg = pd.Series(np.clip(50 + np.cumsum(rng.normal(0, 3, n)) % 60, 0, 100), index=idx)
    fu = pd.Series(rng.normal(1e-4, 5e-5, n), index=idx)
    gt = pd.Series(rng.uniform(0, 100, n), index=idx)
    return px, fg, fu, gt


@pytest.fixture(scope="module")
def full():
    px, fg, fu, gt = _synth()
    return _synth(), krypto.berechne(px, fg, fu, gt)


def test_kein_blick_in_die_zukunft(full):
    (px, fg, fu, gt), o = full
    cut = px.index[1000]
    o2 = krypto.berechne(px[px.index <= cut], fg, fu, gt)
    cols = list(krypto.IND) + ["n_bull"]
    a, b = o.loc[:cut, cols], o2[cols]
    assert b[["hmm", "msar"]].notna().sum().min() > 50          # HMM und MS-AR sind im Testzeitraum aktiv
    pd.testing.assert_frame_equal(a, b, check_exact=False, rtol=1e-6, atol=1e-6)


def test_werte_im_bereich_und_regel(full):
    _, o = full
    v = o.dropna(subset=list(krypto.IND))
    assert len(v) > 100
    for k in krypto.IND:
        assert v[k].between(0, 100).all(), k
    bull = sum((v[k] > 50).astype(int) for k in ("sent", "mom", "hmm", "atrf", "msar")) + (v["crash"] < 50).astype(int)
    assert (bull == v["n_bull"]).all()
    exp = np.select([bull >= 4, bull <= 2], ["gruen", "rot"], "gelb")
    assert (v["regime"].values == exp).all()


def test_trends_erst_nach_wochenende():
    idx = pd.date_range("2020-01-01", "2022-12-31", freq="D")
    w = pd.DataFrame({"gt": np.arange(len(idx[::7])) % 50 + 1.0, "partial": 0}, index=idx[::7])
    w.iloc[-1, w.columns.get_loc("partial")] = 1
    m = pd.DataFrame({"gt": 10.0, "partial": 0}, index=pd.date_range("2015-01-01", "2022-12-01", freq="MS"))
    a = krypto.trends_pct(idx, m, w)
    # Wert der Woche ab Tag d darf erst ab d+7 wirken: Aendern der letzten fertigen Woche aendert nichts davor
    w2 = w.copy(); w2.iloc[-2, 0] = 999
    b = krypto.trends_pct(idx, m, w2)
    first = w.index[-2] + pd.Timedelta(days=7)
    assert a[a.index < first].equals(b[b.index < first])
    assert (a[a.index >= first] != b[b.index >= first]).any()
    # unfertige Woche (partial) wird nie genutzt
    w3 = w.copy(); w3.iloc[-1, 0] = 999
    assert krypto.trends_pct(idx, m, w3).equals(a)


def test_backtest_handelt_erst_am_folgetag(monkeypatch):
    monkeypatch.setattr(krypto, "KOSTEN_BP", 0)
    idx = pd.date_range("2016-01-01", "2023-12-31", freq="D")
    rng = np.random.default_rng(0)
    c = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, .03, len(idx)))), index=idx)
    up = c.pct_change() > 0
    o = pd.DataFrame({"close": c})
    for k in krypto.IND:
        o[k] = np.where(up, 80.0, 20.0) if k != "crash" else np.where(up, 20.0, 80.0)
    o["regime"] = np.where(up, "gruen", "rot")
    bt = krypto.backtest(o, shifts=50)
    kons = next(r for r in bt["rows"] if r["k"] == "konsens")
    # Signal kennt die Rendite desselben Tages; ab t+1 gehandelt (ohne Kosten) darf daraus kein Vorteil entstehen.
    # Am selben Tag gehandelt laege die Sharpe Ratio ueber 10.
    assert abs(kons["oos"]["sharpe"]) < 1.0 and abs(kons["is"]["sharpe"]) < 1.0


def test_backtest_kurze_historie_ohne_absturz():
    """Krypto mit kurzer Historie (z. B. Solana): Zeitraeume unter 250 Tagen liefern None statt Kennzahlen."""
    idx = pd.date_range("2022-06-01", "2023-06-30", freq="D")
    rng = np.random.default_rng(1)
    o = pd.DataFrame({"close": 100 * np.exp(np.cumsum(rng.normal(0, .03, len(idx))))}, index=idx)
    for k in krypto.IND:
        o[k] = rng.uniform(0, 100, len(idx))
    o["regime"] = np.where(rng.uniform(size=len(idx)) > .5, "gruen", "rot")
    bt = krypto.backtest(o, shifts=20)
    assert all(r["is"] is None for r in bt["rows"]) and bt["p"]["is"] is None
    assert all(r["oos"] is not None for r in bt["rows"]) and bt["p"]["oos"] is not None


def test_ohne_funding_und_trends(full):
    """Fehlt Funding bzw. Google Trends (z. B. vor Start des Perpetuals), rechnen die Indikatoren mit dem Rest."""
    (px, fg, _, _), _ = full
    o = krypto.berechne(px, fg, pd.Series(dtype=float), pd.Series(np.nan, index=px.index))
    v = o.dropna(subset=list(krypto.IND))
    assert len(v) > 100
    for k in krypto.IND:
        assert v[k].between(0, 100).all(), k


def test_assets_eindeutig():
    ids = [a["id"] for a in krypto.ASSETS]
    assert len(ids) == len(set(ids)) and ids[0] == "btc"
    assert all(a["yahoo"].endswith("-USD") and a["deribit"].endswith("PERPETUAL") for a in krypto.ASSETS)


# ---------------------------------------------------------------- Rohstoffe (gleiche Formeln, Handelstage)
def test_skala_krypto_unveraendert_rohstoffe_umgerechnet():
    k = krypto.skala(365)
    assert [k(n) for n in (3, 7, 14, 30, 90, 180, 365, 1500)] == [3, 7, 14, 30, 90, 180, 365, 1500]
    r = krypto.skala(252)
    assert [r(n) for n in (3, 7, 14, 30, 365)] == [2, 5, 10, 21, 252]


def test_rohstoff_ohne_blick_in_die_zukunft_und_ohne_krypto_quellen():
    """Rohstoffe: nur Werktage, kein Fear & Greed, kein Funding, kein Volumen; Werte am Tag t nur aus Daten bis t."""
    px, _, _, gt = _synth(n=1500, seed=5)
    px = px[px.index.dayofweek < 5].copy()
    px["Volume"] = np.nan
    leer = pd.Series(dtype=float)
    o = krypto.berechne(px, leer, leer, gt, tage=252)
    cut = px.index[800]
    o2 = krypto.berechne(px[px.index <= cut], leer, leer, gt, tage=252)
    cols = list(krypto.IND) + ["n_bull"]
    assert o2[["hmm", "msar"]].notna().sum().min() > 30
    pd.testing.assert_frame_equal(o.loc[:cut, cols], o2[cols], check_exact=False, rtol=1e-6, atol=1e-6)
    v = o.dropna(subset=list(krypto.IND))
    assert len(v) > 100 and all(v[c].between(0, 100).all() for c in krypto.IND)
    bt = krypto.backtest(o, shifts=20, tage=252)
    x = o["close"].pct_change()["2022":].dropna()
    # Rendite p. a. von "nur halten" mit 252 Handelstagen je Jahr
    assert bt["rows"][0]["oos_bh"]["cagr"] == pytest.approx(round(float((1 + x).prod() ** (252 / len(x)) - 1) * 100, 1), abs=0.05)


def test_rohstoffliste():
    ids = [a["id"] for a in krypto.ALLE]
    assert len(ids) == len(set(ids)) and len(krypto.ROHSTOFFE) == 23
    assert all(a["yahoo"].endswith("=F") and a["tage"] == 252 and a["einheit"] for a in krypto.ROHSTOFFE)
    z = {a["id"]: a for a in krypto.ROHSTOFFE}
    assert z["zink"]["yahoo"] == "ZNC=F" and "fest" in z["zink"] and z["zink"]["cftc"] is None
    assert z["holz"]["mindest"] == 500 and all(a["mindest"] == 1500 for a in krypto.ROHSTOFFE if a["id"] != "holz")
